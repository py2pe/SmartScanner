import numpy as np
from scipy import signal
from dataclasses import dataclass

@dataclass
class Hit:
    hz:int
    width:int
    snr:float

def windows(lo,hi,step):
    # Offset center inside each final partial window.
    return [int((a+min(a+step,hi))/2) for a in range(lo,hi,step)]

def spectrum(iq,rate,nfft):
    x=iq[:len(iq)//nfft*nfft].reshape(-1,nfft)
    w=np.hanning(nfft)
    spec=np.fft.fftshift(np.fft.fft(x*w,axis=1),axes=1)
    p=np.mean(abs(spec)**2,axis=0)/(np.sum(w)**2)
    return 10*np.log10(np.maximum(p,1e-15))

def detect(ps,center,rate,lo,hi,threshold,minwidth,maxwidth,step):
    n=len(ps); df=rate/n
    freqs=center+(np.arange(n)-n//2)*df
    # Suppress DC spike and the less reliable edges of the tuner.
    mask=(abs(freqs-center)>3500)&(abs(freqs-center)<=step/2+50000)&(freqs>=lo)&(freqs<=hi)
    if not mask.any(): return [],-150.
    floor=float(np.median(ps[mask]))
    # Two adjacent subthreshold bins may occur within a modulated signal.
    active=(ps>floor+threshold)&mask
    active=signal.convolve(active.astype(int),[1,1,1],mode='same')>=2
    active &= mask
    edges=np.flatnonzero(np.diff(np.r_[False,active,False]))
    hits=[]
    for a,b in zip(edges[::2],edges[1::2]):
        width=(b-a)*df
        if not minwidth<=width<=maxwidth:continue
        weights=10**((ps[a:b]-max(ps[a:b]))/10)
        hz=int(round(np.average(freqs[a:b],weights=weights)))
        hits.append(Hit(hz,int(width),round(float(max(ps[a:b])-floor),1)))
    return sorted(hits,key=lambda x:-x.snr),round(floor,1)

def persistent(first,second,tolerance=3500):
    return [b for b in second if any(abs(a.hz-b.hz)<=tolerance for a in first)]

class FM:
    """Stateful channel extraction, discriminator and voice-band filtering."""
    def __init__(self,rate,offset):
        self.rate=rate;self.offset=offset;self.pos=0
        self.taps=signal.firwin(129,7500,fs=48000)
        self.aa=signal.firwin(129,85000,fs=rate)
        self.aa2=signal.firwin(129,18000,fs=rate/10)
        self.zmid=np.zeros(len(self.aa2)-1,dtype=np.complex128)
        self.midpos=0
        self.z1=np.zeros(len(self.aa)-1,dtype=np.complex128)
        self.z2=np.zeros(len(self.taps)-1,dtype=np.complex128)
        self.last=1+0j
        self.sos=signal.butter(4,[300,3000],fs=48000,btype='bandpass',output='sos')
        self.z3=np.zeros((len(self.sos),2))
    def process(self,iq):
        n=np.arange(len(iq))+self.pos
        x=iq*np.exp(-2j*np.pi*self.offset*n/self.rate)
        x,self.z1=signal.lfilter(self.aa,[1],x,zi=self.z1)
        x=x[(-self.pos)%10::10];self.pos+=len(iq)
        x,self.zmid=signal.lfilter(self.aa2,[1],x,zi=self.zmid)
        nmid=len(x);x=x[(-self.midpos)%5::5];self.midpos+=nmid
        x,self.z2=signal.lfilter(self.taps,[1],x,zi=self.z2)
        if not len(x):return b''
        d=np.angle(x*np.conj(np.r_[self.last,x[:-1]]));self.last=x[-1]
        d,self.z3=signal.sosfilt(self.sos,d,zi=self.z3)
        return (np.clip(d*14000,-32768,32767).astype('<i2')).tobytes()
