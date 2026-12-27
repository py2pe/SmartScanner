"""Experimental continuous I/Q channelizer, one USB owner per RTL.
Each selected carrier receives an independent 96 kS/s complex stream over loopback.
"""
import collections
import logging
import queue
import socket
import threading
import time
import numpy as np
from scipy import signal,fft
from dsp import spectrum, detect, persistent
from digital import authorized_match, scan_voice
from fm_native import fm_candidates, scan_fm
from fm_discovery import evidence
from afc import AFC

LOG=logging.getLogger('scanner')
INPUT_RATE=2400000
OUTPUT_RATE=96000
BLOCK=120000   # 50 ms, divisible by both decimators
MAX_CHANNELS=4

class Decimator:
    def __init__(self,taps,factor):
        self.taps=np.asarray(taps,dtype=np.float32);self.factor=factor
        n=((len(taps)-1+factor-1)//factor)*factor
        self.history=np.zeros(n,np.complex64)
    def process(self,x):
        if len(x)%self.factor:raise ValueError('bloco de decimação desalinhado')
        n=len(self.history)
        joined=np.concatenate((self.history,x))
        y=signal.upfirdn(self.taps,joined,down=self.factor)
        self.history=joined[-n:].copy()
        return y[n//self.factor:n//self.factor+len(x)//self.factor].astype(np.complex64,copy=False)

OVERLAP=5000
FFT_N=BLOCK+OVERLAP
OUT_N=FFT_N//25
BINS=np.rint(fft.fftfreq(OUT_N)*OUT_N).astype(np.int64)
def filter_fft(taps,cutoff):
    return fft.fft(signal.firwin(taps,cutoff,fs=INPUT_RATE).astype(np.float32),n=FFT_N)[BINS%FFT_N].astype(np.complex64)
FILTERS={'wide':filter_fft(1201,34000),
         'narrow':filter_fft(2501,9000),
         'tetra':filter_fft(1801,17000)}

class Wideband:
    """Shared overlap-save FFT per receiver; all channels use the same spectrum."""
    def __init__(self):
        self.history=np.zeros(OVERLAP,dtype=np.complex64);self.pos=0
    def process(self,x):
        if len(x)!=BLOCK:raise ValueError('bloco IQ inválido')
        joined=np.concatenate((self.history,x))
        self.history=joined[-OVERLAP:].copy()
        frame=(fft.fft(joined,workers=1),self.pos)
        self.pos+=BLOCK
        return frame

class Channelizer:
    """Frequency-domain downconversion with finite FIR and fractional-bin correction."""
    def __init__(self,offset,band='wide'):
        self.offset=offset;self.filter=FILTERS[band]
        self.bin=int(round(offset*FFT_N/INPUT_RATE))
        self.indices=(self.bin+BINS)%FFT_N
        self.residual=offset-self.bin*INPUT_RATE/FFT_N
        self.local=np.exp(-2j*np.pi*self.residual*np.arange(BLOCK//25)/OUTPUT_RATE).astype(np.complex64)
        self._standalone=None
    def extract(self,frame):
        bins,pos=frame
        y=fft.ifft(bins[self.indices]*self.filter,workers=1)[OVERLAP//25:]/25
        phase=np.exp(-2j*np.pi*((self.offset*pos/INPUT_RATE-self.bin*OVERLAP/FFT_N)%1))
        return y*self.local*np.complex64(phase)
    def process(self,x):
        if self._standalone is None:self._standalone=Wideband()
        return self.extract(self._standalone.process(x))

class IQServer:
    """Bounded FIFO, no silent loss after connection. Slow consumers are isolated."""
    def __init__(self,hz,stop):
        self.stop=stop;self.q=queue.Queue(maxsize=12)
        self.socket=socket.socket();self.socket.bind(('127.0.0.1',0));self.socket.listen(1)
        self.socket.settimeout(.15);self.connected=False
        self.spec=f'iqtcp:127.0.0.1:{self.socket.getsockname()[1]}:{OUTPUT_RATE}:cs16:{hz}'
        self.thread=threading.Thread(target=self.run,daemon=True);self.thread.start()
    def run(self):
        try:
            while not self.stop.is_set():
                try:conn,_=self.socket.accept();break
                except socket.timeout:continue
            else:return
            with conn:
                conn.settimeout(.5);self.connected=True
                while not self.stop.is_set():
                    try:data=self.q.get(timeout=.15)
                    except queue.Empty:continue
                    conn.sendall(data)
        except OSError:
            if not self.stop.is_set():LOG.warning('Canal IQ encerrado: consumidor desconectado ou lento')
        finally:self.stop.set();self.socket.close()
    def feed(self,y):
        if self.stop.is_set():return
        v=np.empty(len(y)*2,dtype='<i2')
        v[::2]=np.clip(y.real*32768,-32768,32767)
        v[1::2]=np.clip(y.imag*32768,-32768,32767)
        try:self.q.put_nowait(v.tobytes())
        except queue.Full:
            if self.connected:
                LOG.warning('Fila IQ individual cheia; encerrando apenas este canal')
                self.stop.set()
            else:
                try:self.q.get_nowait()
                except queue.Empty:pass
                try:self.q.put_nowait(v.tobytes())
                except queue.Full:pass
    def close(self):
        self.stop.set();self.thread.join(1)

class StopView:
    def __init__(self,a,b):self.a=a;self.b=b
    def is_set(self):return self.a.is_set() or self.b.is_set()

class ChannelApp:
    """Per-carrier control/status; DB and authorization remain in the real application."""
    def __init__(self,app,event,hz,position=1):
        self.parent=app;self.stop=StopView(app.stop,event);self.skip=set()
        self.pause=set();self.recheck=set()
        self.status={'position':position,'frequency':hz,'status':'iniciando','protocol':None,'active_slots':[],'recordings_live':[]}
    def __getattr__(self,k):return getattr(self.parent,k)
    def update(self,i,**kw):
        with self.parent.lock:self.status.update(kw)

class Job:
    def __init__(self,app,r,center,entry,position=1):
        self.entry=entry;self.hz=entry['hz'];self.event=threading.Event()
        self.proxy=ChannelApp(app,self.event,self.hz,position)
        band='tetra' if entry['mode']=='tetra' else 'narrow'
        self.extract=Channelizer(self.hz-center,band)
        self.native_afc=band=='tetra'
        self.afc=AFC(OUTPUT_RATE,app.cfg.get('afc_max_hz',2500) if app.cfg.get('afc_enabled',True) and not self.native_afc else 0,band)
        self.server=IQServer(self.hz,self.event)
        self.voice=False
        self.thread=threading.Thread(target=self.run,args=(r,),daemon=True)
        try:self.thread.start()
        except BaseException:self.server.close();raise
    def run(self,r):
        try:
            if self.entry['mode']=='fm':
                self.voice=scan_fm(self.proxy,r,self.hz,self.entry.get('automatic',False),input_spec=self.server.spec)
            else:self.voice=scan_voice(self.proxy,r,self.entry,input_spec=self.server.spec)
        except Exception as e:
            LOG.exception('RTL%d canal %.6f MHz',r['id'],self.hz/1e6)
            self.proxy.update(r['id'],status='erro',error=str(e))
        finally:self.event.set();self.server.close()
    def feed(self,frame):
        if not self.event.is_set():
            y=self.afc.process(self.extract.extract(frame))
            self.server.feed(y)
            self.proxy.update(None,afc_hz=int(self.afc.offset),afc_status='nativo DSD-neo' if self.native_afc else self.afc.status if self.afc.limit else 'desativado')
    def close(self):
        self.event.set()

# A TETRA carrier occupies about 25 kHz. Several FFT peaks can be
# reported inside it; using the narrow-mode tolerance for TETRA opens
# duplicate decoders. Keep 6.25 kHz narrow and 25 kHz TETRA neighbors distinct.
NARROW_GUARD_HZ=3000
TETRA_GUARD_HZ=10000

def same_carrier(hz,mode,other_hz,other_mode):
    guard=TETRA_GUARD_HZ if 'tetra' in (mode,other_mode) else NARROW_GUARD_HZ
    return abs(hz-other_hz)<=guard

def candidates(app,r,center,hits,spectra,iq,scheduler,fmd,excluded):
    """Existing explicit authorizations and RF classification remain mandatory."""
    cfg=app.cfg;i=r['id'];now=time.monotonic()
    # Reservations include channels already attempted in this held window.
    # Preserve their mode even after the decoder exits. Never mutate caller state.
    reserved=dict(excluded)
    rejected=set()
    def unavailable(hz,mode=None):
        return (hz in rejected or app.blocked(hz) or abs(hz-center)>1_050_000
                or any(same_carrier(hz,mode,x,m) for x,m in reserved.items()))
    result=[]
    def add(e):
        hz=e['hz'];mode=e['mode']
        if unavailable(hz,mode):
            rejected.add(hz)
            return
        if (mode=='fm' and not app.decoder['available']) or (mode!='fm' and not app.decoder['integrated']):
            rejected.add(hz)
            return
        reserved[hz]=mode;result.append(e)
    for hz,_ in fm_candidates(cfg,r,center,spectra):
        if now-app.fm_attempts.get((i,hz),-100)>=3:add({'hz':hz,'mode':'fm'})
    for h in hits:
        e=authorized_match(cfg,r,h.hz)
        if e and now-app.digital_attempts.get((i,e['hz']),-100)>=8:add(dict(e))
    for h in fmd.candidates(cfg,r,hits,lambda hz:authorized_match(cfg,r,hz) is not None,unavailable,now):
        if unavailable(h.hz):continue
        hz=int(round(h.hz/500)*500)
        # Existing positive FM classifier needs >=100 ms.
        ok,metrics=evidence(iq,INPUT_RATE,center,hz,h.width)
        if metrics.get('digital_pattern'):fmd.mark_suspect(hz,now)
        if ok and h.snr>=max(12,r.get('snr_db',cfg['snr_db'])):add({'hz':hz,'mode':'fm','automatic':True})
    if app.decoder['integrated']:
        while len(result)<MAX_CHANNELS:
            e=scheduler.choose(cfg,r,hits,unavailable,lambda hz:authorized_match(cfg,r,hz) is not None,
                               lambda hz:app.fm_allowed(r,hz))
            if not e:break
            add(e)
    return [e for e in result if (e['mode']=='fm' and app.decoder['available']) or (e['mode']!='fm' and app.decoder['integrated'])]

def finish(app,r,job,scheduler,fmd):
    e=job.entry;hz=job.hz;i=r['id']
    if e['mode']=='fm':
        app.fm_attempts[(i,hz)]=time.monotonic()
        if e.get('automatic'):fmd.finish_fm(app.cfg,hz,time.monotonic())
    elif e.get('automatic'):
        scheduler.finish(app.cfg,e,job.voice)
        if job.voice:fmd.mark_digital(hz,time.monotonic())
    else:
        app.digital_attempts[(i,hz)]=time.monotonic()
        if job.voice:fmd.mark_digital(hz,time.monotonic())

def run_window(app,r,radio,center,hits,spectra,iq,scheduler,fmd,on_clipping=None):
    """Hold a single RF window while any selected carrier remains active.
    New carriers may fill free slots while this window is held.
    """
    i=r['id'];limit=r.get('max_channels',app.cfg.get('max_channels_per_rtl',4))
    jobs=[];visited={};wideband=Wideband()
    def replenish(h,p,z):
        free=limit-len(jobs)
        if free<=0 or not app.allow_new_decoder():return
        entries=candidates(app,r,center,h,p,z,scheduler,fmd,visited)
        for e in entries[:free]:
            if not app.decoder_slots.acquire(blocking=False):break
            try:
                position=next(n for n in range(1,limit+1) if n not in {j.proxy.status['position'] for j in jobs})
                job=Job(app,r,center,e,position);jobs.append(job);visited[e['hz']]=e['mode']
            except BaseException:
                app.decoder_slots.release();raise
    def retire(job):
        job.thread.join()
        finish(app,r,job,scheduler,fmd)
        app.decoder_slots.release()
    try:
        replenish(hits,spectra,iq)
        if not jobs:return False
        radio.start_continuous()
        recent=collections.deque(maxlen=4);next_probe=time.monotonic()+1
        while jobs and not app.stop.is_set():
            with app.lock:
                if i in app.skip or i in app.pause or i in app.recheck:
                    app.skip.discard(i);break
            for j in list(jobs):
                if not j.thread.is_alive():
                    retire(j);jobs.remove(j)
            if not jobs:break
            z,clip=radio.read_continuous(BLOCK)
            if clip>.015:
                # Never deliver saturated samples as valid voice.
                app.update(i,status='saturação — reduza ganho',clip=round(clip,4))
                if on_clipping:on_clipping(clip)
                break
            frame=wideband.process(z)
            for j in jobs:j.feed(frame)
            recent.append(z)
            now=time.monotonic()
            if now>=next_probe:
                next_probe=now+1
                if len(jobs)<limit and len(recent)==4:
                    nfft=app.cfg['fft_size'];a,b=list(recent)[-2:]
                    p=[spectrum(x,INPUT_RATE,nfft) for x in (a,b)]
                    hs=[detect(x,center,INPUT_RATE,r['start_hz'],r['stop_hz'],r.get('snr_db',app.cfg['snr_db']),
                               app.cfg['min_width_hz'],app.cfg['max_width_hz'],app.cfg['step_hz'])[0] for x in p]
                    replenish(persistent(*hs),p,np.concatenate(list(recent)))
            with app.lock:
                state=[dict(j.proxy.status) for j in jobs]
                app.update(i,status=f'multicanal: {len(jobs)}/{limit}',channels=state,frequency=None,protocol=None,hold_remaining=None)
        return True
    finally:
        for j in jobs:j.close()
        for j in jobs:retire(j)
        app.update(i,channels=[])
