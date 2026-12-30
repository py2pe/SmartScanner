"""Backward-compatible receiver bands and window plan, in integer Hz."""
from dataclasses import dataclass

MIN_HZ = 24_000_000
MAX_HZ = 1_800_000_000
MAX_BANDS = 64
PROTOCOLS = {'fm', 'dmr', 'p25', 'p25p2', 'nxdn', 'tetra'}
RECORDING_POLICIES = ('legacy','scan','record')

def receiver_ranges(receiver):
    """Use ranges exclusively when present. Legacy start/stop remains valid."""
    raw = receiver.get('ranges')
    if 'ranges' not in receiver:
        raw = [{'start_hz': receiver['start_hz'], 'stop_hz': receiver['stop_hz']}]
    if not isinstance(raw, list) or not 1 <= len(raw) <= MAX_BANDS:
        raise ValueError('Configure de 1 a 64 faixas por receptor')
    bands = []
    for band in raw:
        if not isinstance(band, dict):
            raise ValueError('Faixa inválida')
        lo, hi = band.get('start_hz'), band.get('stop_hz')
        if type(lo) is not int or type(hi) is not int or not MIN_HZ <= lo < hi <= MAX_HZ:
            raise ValueError('Faixa inválida: limites inteiros em Hz, 24–1800 MHz')
        bands.append((lo, hi))
    ordered = sorted(bands)
    if any(b[0] <= a[1] for a,b in zip(ordered,ordered[1:])):
        raise ValueError('Faixas do mesmo receptor não podem se sobrepor ou tocar; una intervalos adjacentes')
    return bands

def contains(receiver, hz):
    return any(lo <= hz <= hi for lo, hi in receiver_ranges(receiver))

def contains_interval(receiver, start, stop):
    return any(lo <= start < stop <= hi for lo,hi in receiver_ranges(receiver))

def protocols_for_interval(receiver, start, stop=None):
    """Return modes of the one band containing the requested point/interval."""
    if stop is None: stop=start
    bands=receiver_ranges(receiver)
    raw=receiver.get('ranges')
    for i,(lo,hi) in enumerate(bands):
        if lo <= start <= stop <= hi:
            return set(raw[i].get('protocols',receiver['protocols']) if raw else receiver['protocols'])
    return set()

def recording_policy(receiver, start, stop=None):
    """A band is the authorization boundary. Legacy configs use their old lists."""
    if stop is None: stop=start
    raw=receiver.get('ranges')
    for i,(lo,hi) in enumerate(receiver_ranges(receiver)):
        if lo <= start <= stop <= hi:
            return raw[i].get('recording_policy','legacy') if raw is not None else receiver.get('recording_policy','legacy')
    return 'scan'

def recording_protocols_for_interval(receiver,start,stop=None):
    return set() if recording_policy(receiver,start,stop)=='scan' else protocols_for_interval(receiver,start,stop)

def has_recording_mode(cfg,protocols):
    return any(recording_policy(r,lo,hi)=='record' and bool(set(protocols)&protocols_for_interval(r,lo,hi))
               for r in cfg['receivers'] for lo,hi in receiver_ranges(r))

def active_receiver(receiver, lo, hi):
    """Narrow a worker's view to the current configured band, never its envelope."""
    result = dict(receiver, start_hz=lo, stop_hz=hi,
                  protocols=[m for m in receiver['protocols'] if m in recording_protocols_for_interval(receiver,lo,hi)],
                  recording_policy=recording_policy(receiver,lo,hi))
    result.pop('ranges', None)
    return result

@dataclass(frozen=True)
class ScanWindow:
    band: int
    lo: int
    hi: int
    center: int

def window_plan(receiver, step):
    """Reuse the legacy window geometry separately for every band."""
    from dsp import windows
    return [ScanWindow(idx, lo, hi, center)
            for idx,(lo,hi) in enumerate(receiver_ranges(receiver),1)
            for center in windows(lo,hi,step)]

def validate_receivers(cfg):
    receivers = cfg.get('receivers')
    if not isinstance(receivers,list):
        raise ValueError('receivers deve ser uma lista')
    if 'next_receiver_id' in cfg and (type(cfg['next_receiver_id']) is not int or cfg['next_receiver_id']<1):
        raise ValueError('Próximo ID de receptor inválido')
    ids, serials = set(), set()
    for r in receivers:
        if not isinstance(r, dict):
            raise ValueError('Receptor inválido')
        rid, serial = r.get('id'), r.get('serial')
        if type(rid) is not int or rid < 1 or rid in ids:
            raise ValueError('IDs positivos e únicos por receptor')
        if not isinstance(serial,str) or not serial.strip() or serial in serials:
            raise ValueError('Seriais USB não vazios e únicos por receptor')
        ids.add(rid); serials.add(serial)
        receiver_ranges(r)
        if 'recording_policy' in r:
            raise ValueError('Modo de gravação deve estar na faixa, não no receptor')
        modes = r.get('protocols')
        if not isinstance(modes,list) or not modes or any(not isinstance(m,str) or m not in PROTOCOLS for m in modes):
            raise ValueError('Protocolos inválidos por receptor')
        for band in r.get('ranges',[]):
            if band.get('recording_policy','legacy') not in RECORDING_POLICIES:
                raise ValueError('Modo de gravação inválido na faixa')
            if 'protocols' in band:
                selected=band['protocols']
                if not isinstance(selected,list) or not selected or any(not isinstance(m,str) or m not in modes for m in selected) or len(set(selected))!=len(selected):
                    raise ValueError('Protocolos inválidos ou duplicados na faixa')
        if type(r.get('ppm')) is not int or not -200 <= r['ppm'] <= 200:
            raise ValueError('PPM inválido')
