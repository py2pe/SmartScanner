"""Per-window RF gain control. Changes only at RF acquisition boundaries."""
import math
from dataclasses import dataclass

MODES=('manual','native','smart')
def validate_receiver_gain(r):
    mode=r.setdefault('gain_mode','manual')
    if mode not in MODES:raise ValueError('Modo de ganho RF inválido')
    for k,default in [('gain_db',28),('gain_min_db',15),('gain_max_db',45)]:
        v=r.setdefault(k,default)
        if type(v) not in (int,float) or not math.isfinite(v) or not 0<=v<=50:
            raise ValueError('Ganho RF deve estar entre 0 e 50 dB')
    if r['gain_min_db']>r['gain_max_db']:raise ValueError('Ganho mínimo maior que máximo')
    return r

def validate_gain_config(cfg):
    for r in cfg['receivers']:
        validate_receiver_gain(r)
        if r['gain_mode']!='manual' and not cfg.get('multichannel_enabled',False):
            raise ValueError('AGC RF requer modo multicanal')

@dataclass
class Memory:
    gain:float
    quiet:int=0

class SmartGain:
    """Conservative headroom controller, not a per-channel SNR optimizer."""
    def __init__(self,r,steps):
        self.steps=sorted(set(float(x) for x in steps if r['gain_min_db']<=x<=r['gain_max_db']))
        if not self.steps:raise ValueError('Nenhum ganho suportado no intervalo AGC inteligente')
        self.initial=min(self.steps,key=lambda x:abs(x-r['gain_db']))
        self.memory={}
    def state(self,nominal):
        if nominal not in self.memory:self.memory[nominal]=Memory(self.initial)
        return self.memory[nominal]
    def desired(self,nominal):return self.state(nominal).gain
    def observe(self,nominal,clip,peak,strongest_snr=None):
        m=self.state(nominal);old=m.gain
        if clip>.003 or peak>.90:
            # Large reductions for clipping, smaller ones for approaching full scale.
            delta=8 if clip>.015 else 4
            lower=[x for x in self.steps if x<=old-delta]
            m.gain=max(lower) if lower else self.steps[0]
            m.quiet=0
        elif peak<.24 and clip<.0001 and (strongest_snr is None or strongest_snr<20):
            m.quiet+=1
            if m.quiet>=2:
                m.gain=next((x for x in self.steps if x>old),old)
                m.quiet=0
        else:m.quiet=0
        return m.gain
