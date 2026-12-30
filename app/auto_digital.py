"""Range-authorized automatic digital voice discovery, bounded per-receiver scheduler."""
from receiver_ranges import receiver_ranges, contains, contains_interval, recording_policy, recording_protocols_for_interval
from dataclasses import dataclass
import time

PROTOCOLS={'dmr','p25','p25p2','nxdn','tetra'}

def validate_auto(cfg):
    scopes=cfg.get('automatic_digital_scopes',[])
    if not isinstance(scopes,list):
        raise ValueError('automatic_digital_scopes deve ser lista')
    receivers={r['id']:r for r in cfg['receivers']}
    for s in scopes:
        r=receivers.get(s.get('receiver'))
        a,b=s.get('start_hz'),s.get('stop_hz')
        protos=s.get('protocols')
        if not r or type(a) is not int or type(b) is not int or not contains_interval(r,a,b):
            raise ValueError(f'Escopo digital RTL{s.get("receiver")}: {a}–{b} Hz fora da faixa')
        if not isinstance(protos,list) or not protos or not set(protos)<=PROTOCOLS.intersection(recording_protocols_for_interval(r,a,b)):
            raise ValueError(f'Escopo digital RTL{s.get("receiver")}: protocolos incompatíveis em {a}–{b} Hz')
    if cfg.get('automatic_digital_enabled',False) and not scopes:
        raise ValueError('Cadastre intervalos autorizados para gravação automática')
    if not 2<=float(cfg.get('automatic_probe_seconds',4))<=12:
        raise ValueError('Tempo de validação automático inválido')
    if not 5<=float(cfg.get('automatic_retry_seconds',25))<=300:
        raise ValueError('Intervalo de nova tentativa inválido')

def scoped_protocols(cfg,r,hz):
    eligible=recording_protocols_for_interval(r,hz)&PROTOCOLS
    if not eligible:return set()
    if recording_policy(r,hz)=='record':return eligible
    if not cfg.get('automatic_digital_enabled',False):return set()
    result=set()
    for s in cfg.get('automatic_digital_scopes',[]):
        if s['receiver']==r['id'] and s['start_hz']<=hz<=s['stop_hz']:
            result.update(s['protocols'])
    return result&eligible

def entry_valid(cfg,r,entry):
    if not entry.get('automatic'):return False
    allowed=scoped_protocols(cfg,r,entry['hz'])
    return bool(allowed and set(entry['protocols'])<=allowed and
                (entry['mode']=='auto' and set(entry['protocols'])-{'tetra'} or
                 entry['mode']=='tetra' and 'tetra' in entry['protocols']))

@dataclass
class Visit:
    hz:int
    last:float=-1e9
    next_at:float=-1e9
    tried:int=0
    last_mode:str=''
    known:str=''

class Scheduler:
    """Each RTL has its own instance. Strong idle carriers cannot monopolize a window."""
    def __init__(self):
        self.visits={}
    def _key(self,hz):
        # Centroid drift up to 2 kHz maps to the same visit; nearby 6.25k channels stay distinct.
        matches=[k for k in self.visits if abs(k-hz)<=2000]
        return min(matches,key=lambda k:abs(k-hz)) if matches else hz
    def choose(self,cfg,r,hits,blocked,explicit,known_fm,now=None):
        now=time.monotonic() if now is None else now
        choices=[]
        seen=set()
        for h in hits:
            # Fine approximation, not a guaranteed licensed channel raster.
            hz=int(round(h.hz/500)*500)
            if not scoped_protocols(cfg,r,hz) or blocked(hz) or explicit(hz) or known_fm(hz):continue
            key=self._key(hz)
            if key in seen:continue
            seen.add(key)
            v=self.visits.get(key)
            if v is None:
                if len(self.visits)>=2048:
                    victim=min(self.visits,key=lambda k:self.visits[k].last)
                    del self.visits[victim]
                v=self.visits[key]=Visit(hz)
            if now<v.next_at:continue
            choices.append((v.last,-h.snr,key,h, hz))
        if not choices:return None
        _,_,key,h,hz=min(choices,key=lambda x:x[:3])
        v=self.visits[key]
        allowed=scoped_protocols(cfg,r,hz)
        generic=bool(allowed-{'tetra'});tetra='tetra' in allowed
        if generic and tetra:
            if v.known in ('tetra','auto'):mode=v.known
            elif v.last_mode:mode='tetra' if v.last_mode=='auto' else 'auto'
            else:mode='tetra' if h.width>=18000 else 'auto'
        else:mode='tetra' if tetra else 'auto'
        protocols=sorted({'tetra'} if mode=='tetra' else allowed-{'tetra'})
        return {'hz':hz,'mode':mode,'automatic':True,'protocols':protocols,'visit_key':key}
    def finish(self,cfg,entry,voice,now=None):
        now=time.monotonic() if now is None else now
        v=self.visits.get(entry['visit_key'])
        if v is None:return
        v.last=now;v.last_mode=entry['mode'];v.tried+=1
        if voice:v.known=entry['mode']
        elif v.known==entry['mode']:v.known=''
        v.next_at=now+(8 if voice else float(cfg.get('automatic_retry_seconds',25)))
