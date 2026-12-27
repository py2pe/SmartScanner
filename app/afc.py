"""Bounded per-channel carrier centering. No hardware tuning or PPM changes."""
import numpy as np
from scipy import fft

DEFAULTS={'afc_enabled':True,'afc_max_hz':2500}
def validate_afc(cfg):
    for key,value in DEFAULTS.items():cfg.setdefault(key,value)
    if type(cfg['afc_enabled']) is not bool:raise ValueError('afc_enabled deve ser booleano')
    if type(cfg['afc_max_hz']) is not int or not 0<=cfg['afc_max_hz']<=2500:
        raise ValueError('afc_max_hz deve estar entre 0 e 2500')
    return cfg

class AFC:
    """Estimate center from uncorrected IQ; smoothly rotate with continuous phase.
    Only accept consistent, sufficiently concentrated spectrum; freeze on noise.
    Never chase adjacent carriers or change the archived nominal frequency.
    """
    def __init__(self,rate=96000,limit=2500,band='narrow'):
        self.rate=rate;self.limit=limit;self.band=band
        self.offset=0.;self.phase=0.;self.status='aguardando'
        self.n=1024
        self.window=np.hanning(self.n).astype(np.float32)
        self.freq=fft.fftshift(fft.fftfreq(self.n,1/rate))
        self.passband=abs(self.freq)<(14500 if band=='tetra' else 8000)
        self.reference=(abs(self.freq)> (16500 if band=='tetra' else 10000))&(abs(self.freq)<(19000 if band=='tetra' else 12500))
        self.spectrum=None;self.blocks=0;self.previous=None
        self.sample_index=None
    def estimate(self,y):
        # Accumulate four 50 ms blocks. Spectral quantiles limit isolated loud
        # bins; use the same unrotated stream to estimate absolute offset.
        n=len(y)//self.n
        if not n:return
        f=fft.fftshift(fft.fft(y[:n*self.n].reshape(n,self.n)*self.window,axis=1),axes=1)
        p=np.mean(np.abs(f)**2,axis=0)
        self.spectrum=p if self.spectrum is None else self.spectrum+p
        self.blocks+=1
        if self.blocks<4:return
        p=self.spectrum/self.blocks;self.blocks=0;self.spectrum=None
        f=self.freq[self.passband];power=p[self.passband]
        # A narrow filter shapes even white noise. Use in-band median as a
        # second floor, rather than treating rejected stopband as evidence.
        floor=max(float(np.percentile(power,20)),float(np.median(p[self.reference])),1e-12)
        if float(np.max(power))<floor*8 or float(np.max(power))<1e-7:
            self.previous=None;self.status='sem referência';return
        weights=np.maximum(power-floor*3,0)
        if not np.sum(weights):
            self.previous=None;self.status='sem referência';return
        cumulative=np.cumsum(weights)/np.sum(weights)
        lo,hi=np.interp([.10,.90],cumulative,f)
        estimate=float((lo+hi)/2)
        # Correct quantile bin bias for a narrow carrier; do not clamp
        # out-of-range signals onto the limit, since they may be neighbors.
        estimate+=self.rate/self.n/2
        # Noise-only filtered spectra tend to occupy nearly the whole passband.
        if abs(estimate)>self.limit or hi-lo>(24500 if self.band=='tetra' else 12500):
            self.previous=None;self.status='sem referência';return
        previous=self.previous;self.previous=estimate
        if previous is None or abs(previous-estimate)>450:
            self.status='estimando';return
        target=round((previous+estimate)/100)*50
        delta=target-self.offset
        # Initial correction after two consistent observations; then slew.
        if self.status=='corrigindo' or self.offset:
            delta=float(np.clip(delta,-250,250))
        if abs(delta)>=100 or (not self.offset and delta):
            self.offset=float(np.clip(self.offset+delta,-self.limit,self.limit))
        self.status='corrigindo'
    def process(self,y):
        if not self.limit:return y
        self.estimate(y)
        if self.sample_index is None or len(self.sample_index)!=len(y):
            self.sample_index=np.arange(len(y),dtype=np.float64)
        if not self.offset and not self.phase:return y
        omega=-2*np.pi*self.offset/self.rate
        z=y*np.exp(1j*(self.phase+omega*self.sample_index)).astype(np.complex64)
        self.phase=(self.phase+omega*len(y))%(2*np.pi)
        return z
