import unittest
import copy
import json
from pathlib import Path
import numpy as np
from scipy import signal
from dsp import Hit
from fm_discovery import evidence, allowed, FMDiscovery, validate_fm_auto

class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        self.rng=np.random.default_rng(723)
        self.rate=2400000
        self.center=151010000
        self.hz=151000000
        self.cfg=json.loads((Path(__file__).resolve().parents[1]/'config.json').read_text())
        self.r=self.cfg['receivers'][0]
        self.cfg.update(automatic_fm_enabled=True,automatic_fm_scopes=[dict(receiver=1,start_hz=148000000,stop_hz=174000000)])
    def iq(self,d):
        # Synthesize at 48 kHz, interpolate phase before producing wideband IQ.
        f=signal.resample_poly(d,50,1)
        t=np.arange(len(f))/self.rate
        return (.25*np.exp(2j*np.pi*(np.cumsum(f)/self.rate+(self.hz-self.center)*t))+
                .004*(self.rng.normal(size=len(f))+1j*self.rng.normal(size=len(f)))).astype('complex64')
    def test_speech_like_nfm(self):
        t=np.arange(19200)/48000
        x=signal.sosfilt(signal.butter(3,[320,2700],fs=48000,btype='bandpass',output='sos'),self.rng.normal(size=len(t)))
        x=x/np.std(x)*800*(.55+.45*np.sin(2*np.pi*4*t)**2)
        ok,m=evidence(self.iq(x),self.rate,self.center,self.hz,12000)
        self.assertTrue(ok,m)
    def test_constant_carrier(self):
        ok,m=evidence(self.iq(np.zeros(19200)),self.rate,self.center,self.hz,2000)
        self.assertFalse(ok,m)
    def test_ctcss_only(self):
        t=np.arange(19200)/48000
        ok,m=evidence(self.iq(500*np.sin(2*np.pi*123*t)),self.rate,self.center,self.hz,2000)
        self.assertFalse(ok,m)
    def test_data_symbol_clocks(self):
        for baud in (2400,4800,6000):
            with self.subTest(baud=baud):
                v=np.repeat(self.rng.choice([-1800,-600,600,1800],size=int(baud*.4)),48000//baud)
                v=signal.sosfilt(signal.butter(3,baud*.7,fs=48000,output='sos'),v)
                ok,m=evidence(self.iq(v),self.rate,self.center,self.hz,12500)
                self.assertFalse(ok,m)
    def test_wideband(self):
        self.assertFalse(evidence(np.zeros(500000),self.rate,self.center,self.hz,25000)[0])
    def test_scope_and_cooldown(self):
        validate_fm_auto(self.cfg)
        hit=Hit(self.hz,12000,20);d=FMDiscovery()
        self.assertTrue(allowed(self.cfg,self.r,self.hz))
        self.assertFalse(allowed(self.cfg,self.cfg['receivers'][1],375000000))
        self.assertEqual(d.candidates(self.cfg,self.r,[hit],lambda _:False,lambda _:False,0),[hit])
        self.assertFalse(d.candidates(self.cfg,self.r,[hit],lambda _:True,lambda _:False,0))
        self.assertFalse(d.candidates(self.cfg,self.r,[hit],lambda _:False,lambda _:True,0))
        d.finish_fm(self.cfg,self.hz,0)
        self.assertFalse(d.candidates(self.cfg,self.r,[hit],lambda _:False,lambda _:False,1))
        d.mark_digital(self.hz,10)
        self.assertFalse(d.candidates(self.cfg,self.r,[hit],lambda _:False,lambda _:False,20))
        self.assertTrue(d.candidates(self.cfg,self.r,[hit],lambda _:False,lambda _:False,311))
    def test_bad_scope(self):
        self.cfg['automatic_fm_scopes'][0]['stop_hz']=175000000
        with self.assertRaises(ValueError):validate_fm_auto(self.cfg)

class ConservativeClassification(unittest.TestCase):
    setUp=DiscoveryTests.setUp
    iq=DiscoveryTests.iq
    def test_symbol_suspicion_expires(self):
        d=FMDiscovery();hit=Hit(self.hz,12000,20);no=lambda _:False
        d.mark_suspect(self.hz,1)
        self.assertFalse(d.candidates(self.cfg,self.r,[hit],no,no,2))
        self.assertEqual(d.candidates(self.cfg,self.r,[hit],no,no,22),[hit])
    def test_short_observation_not_fm(self):
        self.assertFalse(evidence(self.iq(np.zeros(4800)),self.rate,self.center,self.hz,10000)[0])
