"""Conservative NFM candidate detection. RF evidence is not a voice/authorization decision."""
from receiver_ranges import receiver_ranges, contains, contains_interval, recording_policy, recording_protocols_for_interval
import numpy as np
from scipy import signal

DEFAULTS = dict(automatic_fm_enabled=False, automatic_fm_scopes=[],
                scan_observation_ms=400, automatic_fm_probe_seconds=3,
                automatic_fm_retry_seconds=8)

def defaults(cfg):
    for key,value in DEFAULTS.items():
        cfg.setdefault(key, value.copy() if isinstance(value,list) else value)

def validate_fm_auto(cfg):
    receivers={r['id']:r for r in cfg['receivers']}
    scopes=cfg.get('automatic_fm_scopes',[])
    if not isinstance(scopes,list):raise ValueError('Escopos FM inválidos')
    for s in scopes:
        r=receivers.get(s.get('receiver'))
        lo,hi=s.get('start_hz'),s.get('stop_hz')
        if not r or type(lo) is not int or type(hi) is not int or not contains_interval(r,lo,hi) or 'fm' not in recording_protocols_for_interval(r,lo,hi):
            raise ValueError(f'Escopo FM RTL{s.get("receiver")}: {lo}–{hi} Hz fora da faixa ou FM desabilitado')
    if cfg.get('automatic_fm_enabled') and not scopes:raise ValueError('Cadastre intervalos FM autorizados')
    for key,lo,hi in [('settle_ms',20,250),('scan_observation_ms',120,800),
                      ('automatic_fm_probe_seconds',1,6),('automatic_fm_retry_seconds',3,120)]:
        if not lo<=float(cfg.get(key,DEFAULTS.get(key,80)))<=hi:raise ValueError('Tempo inválido: '+key)

def allowed(cfg,r,hz):
    if 'fm' not in recording_protocols_for_interval(r,hz):return False
    if recording_policy(r,hz)=='record':return True
    return bool(cfg.get('automatic_fm_enabled') and any(
        s['receiver']==r['id'] and s['start_hz']<=hz<=s['stop_hz'] for s in cfg.get('automatic_fm_scopes',[])))

def _clock_coeff(d):
    """Symbol periodicity in transition energy; require coherent phase on successive slices."""
    e=np.square(np.diff(d,prepend=d[0]))
    total=max(float(np.sum(e)),1e-12)
    t=np.arange(len(e))/48000
    return np.array([np.dot(e,np.exp(-2j*np.pi*k*t))/total for k in (2400,4800,6000,9600,18000)])

def _metrics(y):
    amp=abs(y)
    envelope=float(np.std(amp)/max(np.mean(amp),1e-12))
    d=np.angle(y[1:]*np.conj(y[:-1]))*48000/(2*np.pi)
    d-=np.median(d)
    f,p=signal.welch(d,fs=48000,nperseg=1024)
    def energy(lo,hi):return float(np.sum(p[(f>=lo)&(f<hi)]))
    total=max(energy(100,12000),1e-12)
    voice=energy(300,3400)/total
    rms=float(np.sqrt(energy(300,3400)*(f[1]-f[0])))
    transitions=np.abs(np.diff(d))
    t=np.arange(len(transitions))/48000
    denom=max(float(np.sum(transitions)),1e-12)
    clock=max(float(abs(np.dot(transitions,np.exp(-2j*np.pi*k*t)))/denom)
              for k in (2400,4800,6000,9600,18000))
    bands=np.array([energy(lo,hi) for lo,hi in [(300,650),(650,1100),(1100,1800),(1800,3400)]])
    broad=int(np.sum(bands>max(np.sum(bands)*.025,1e-12)))
    metrics=dict(voice_ratio=round(voice,3),deviation=round(rms),clock=round(clock,3),envelope=round(envelope,3),bands=broad)
    return bool(voice>=.76 and 100<=rms<=4200 and clock<.11 and envelope<.35 and broad>=3),metrics

def evidence(iq,rate,center,hz,width):
    """Conservative FM hypothesis; lack of digital audio is never FM evidence.
    Use two independent observations and reject coherent symbol timing even
    when the demodulated data happens to resemble speech.
    """
    if width>20000 or len(iq)<rate*.18 or rate%48000:return False,{}
    n=np.arange(len(iq),dtype=np.float64)
    mixed=iq*np.exp(-2j*np.pi*(hz-center)*n/rate)
    y=signal.resample_poly(mixed,1,rate//48000)
    y=signal.sosfilt(signal.butter(5,8500,fs=48000,output='sos'),y)[100:]
    # A phase-coherent timing feature survives slice boundaries. Align each
    # slice to integer periods for all tested rates (multiple of 80 samples).
    size=(len(y)//2//80)*80
    if size<4000:return False,{}
    a,b=y[:size],y[size:2*size]
    ok1,m1=_metrics(a);ok2,m2=_metrics(b)
    d=np.angle(y[1:]*np.conj(y[:-1]))*48000/(2*np.pi)
    if len(d)<size*2:size-=80
    c1,c2=_clock_coeff(d[:size]),_clock_coeff(d[size:size*2])
    strength=np.minimum(np.abs(c1),np.abs(c2))
    coherent=np.real(c1*np.conj(c2))>0.65*np.abs(c1)*np.abs(c2)
    digital=bool(np.any((strength>=.035)&coherent))
    metrics=dict(m1,second=m2,symbol_clock=round(float(np.max(strength)),3),digital_pattern=digital)
    if digital or not (ok1 or ok2):return False,metrics
    if ok1 and ok2:return True,metrics
    ok_full,_=_metrics(y)
    return bool(ok_full),metrics

class FMDiscovery:
    def __init__(self):
        self.attempts={}
        self.digital={}
        self.suspects={}
    def _recent(self,table,hz,now):
        return any(abs(x-hz)<=2000 and end>now for x,end in table.items())
    def candidates(self,cfg,r,hits,explicit_digital,blocked,now):
        for table in (self.attempts,self.digital,self.suspects):
            for hz,end in list(table.items()):
                if end<=now:del table[hz]
        return [h for h in hits if allowed(cfg,r,h.hz) and h.width<=20000
                and not explicit_digital(h.hz) and not blocked(h.hz)
                and not self._recent(self.attempts,h.hz,now)
                and not self._recent(self.digital,h.hz,now)
                and not self._recent(self.suspects,h.hz,now)][:2]
    def finish_fm(self,cfg,hz,now):
        self.attempts[hz]=now+float(cfg.get('automatic_fm_retry_seconds',8))
    def mark_suspect(self,hz,now):
        # A possible symbol clock is not a confirmed protocol; retry after a short cooldown.
        self.suspects[hz]=now+20
    def mark_digital(self,hz,now):
        self.digital[hz]=now+300
