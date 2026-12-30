"""Pure candidate-building helpers for authenticated receiver/authorization administration."""
import copy
import hashlib
import json
from receiver_ranges import PROTOCOLS, receiver_ranges, recording_protocols_for_interval, contains_interval, RECORDING_POLICIES

MODES=('fm','dmr','nxdn','p25','p25p2','tetra')
DIGITAL=set(MODES)-{'fm'}
AUTH_FLAGS={
    'authorized_fm_hz':'recording_enabled',
    'digital_authorized':'digital_enabled',
    'automatic_fm_scopes':'automatic_fm_enabled',
    'automatic_digital_scopes':'automatic_digital_enabled',
}
AUTH_KEYS=tuple(AUTH_FLAGS)+tuple(AUTH_FLAGS.values())

def digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,separators=(',',':')).encode()).hexdigest()

def authorization_revision(cfg):
    return digest({k:cfg.get(k,False if k in AUTH_FLAGS.values() else []) for k in AUTH_KEYS})

def range_edit_revision(cfg):
    return digest({'receivers':cfg['receivers'],'authorizations':authorization_revision(cfg)})

def modes_in_band(r,b):
    return b.get('protocols',r['protocols'])

def band_candidate(r,raw):
    receiver_ranges({'ranges':raw})
    modes=[]
    old={(b['start_hz'],b['stop_hz']):b.get('protocols',r['protocols']) for b in r.get('ranges',[])}
    has_explicit=any('protocols' in b for b in raw) or any('protocols' in b for b in r.get('ranges',[]))
    bands=copy.deepcopy(raw)
    for b in bands:
        selected=b.get('protocols',old.get((b['start_hz'],b['stop_hz']),r['protocols']))
        if not isinstance(selected,list) or not selected or any(not isinstance(m,str) or m not in PROTOCOLS for m in selected) or len(set(selected))!=len(selected):
            raise ValueError('Selecione protocolos válidos para cada faixa.')
        modes.extend(selected)
        if has_explicit:b['protocols']=list(selected)
    out=dict(r,ranges=bands,protocols=[m for m in MODES if m in modes] if has_explicit else list(r['protocols']))
    out.pop('start_hz',None);out.pop('stop_hz',None)
    return out

def authorization_conflicts(c):
    """Return all orphaned entries, including disabled authorizations."""
    receivers=c['receivers'];by_id={r['id']:r for r in receivers}
    result=[]
    def add(key,index,item,label):
        result.append(dict(key=key,index=index,item=item,label=label))
    for n,hz in enumerate(c.get('authorized_fm_hz',[])):
        if not any('fm' in recording_protocols_for_interval(r,hz) for r in receivers):
            add('authorized_fm_hz',n,hz,f'FM {hz/1e6:g} MHz')
    for n,a in enumerate(c.get('digital_authorized',[])):
        hz,mode=a['hz'],a['mode']
        if not any((recording_protocols_for_interval(r,hz)&DIGITAL if mode=='auto' else mode in recording_protocols_for_interval(r,hz)) for r in receivers):
            add('digital_authorized',n,a,f'{mode.upper()} {hz/1e6:g} MHz')
    for key in ('automatic_fm_scopes','automatic_digital_scopes'):
        for n,a in enumerate(c.get(key,[])):
            r=by_id.get(a['receiver']);lo,hi=a['start_hz'],a['stop_hz']
            modes={'fm'} if key=='automatic_fm_scopes' else set(a['protocols'])
            if not r or not contains_interval(r,lo,hi) or not modes<=recording_protocols_for_interval(r,lo,hi):
                add(key,n,a,f'RTL {a["receiver"]} · {lo/1e6:g}–{hi/1e6:g} MHz · {", ".join(sorted(m.upper() for m in modes))}')
    return result

class AuthorizationConflict(ValueError):
    def __init__(self,conflicts,token):
        self.conflicts=conflicts;self.token=token
        super().__init__('Autorizações incompatíveis: '+ '; '.join(a['label'] for a in conflicts))

def prune_conflicts(candidate,confirmed_token=None):
    conflicts=authorization_conflicts(candidate)
    if not conflicts:return
    # The exact candidate and current authorization lists must match the preview.
    token=digest({'receivers':candidate['receivers'],'authorizations':authorization_revision(candidate),'conflicts':conflicts})
    if confirmed_token!=token:raise AuthorizationConflict(conflicts,token)
    for key,flag in AUTH_FLAGS.items():
        indexes={a['index'] for a in conflicts if a['key']==key}
        candidate[key]=[a for n,a in enumerate(candidate.get(key,[])) if n not in indexes]
        if not candidate[key]:candidate[flag]=False

def receiver_candidate(cfg,data,devices=(),next_id=None):
    c=copy.deepcopy(cfg);action=data['action']
    if action in ('bands','add_receiver'):
        raw=data['ranges'];receiver_ranges({'ranges':raw})
        if data.get('unified') is True:
            if data.get('revision')!=range_edit_revision(cfg):
                raise ValueError('A configuração mudou. Feche e reabra o editor de faixas.')
            if any(b.get('recording_policy') not in RECORDING_POLICIES for b in raw):
                raise ValueError('Informe o modo de gravação de cada faixa.')
            if any(b['recording_policy']=='record' for b in raw) and data.get('confirm_authorized') is not True:
                raise ValueError('Confirme a autorização para gravar nas faixas selecionadas.')
            if action=='add_receiver' and any(b['recording_policy']=='legacy' for b in raw):
                raise ValueError('Novos receptores: selecione varredura ou gravação autorizada.')
        elif any('recording_policy' in b for b in raw) or (action=='bands' and any('recording_policy' in b for r in cfg['receivers'] if r['id']==data.get('id') for b in r.get('ranges',[]))):
            raise ValueError('Use o editor atualizado para alterar faixas com modo de gravação.')
    if action=='add_receiver':
        serial=data.get('serial')
        matches=[d for d in devices if d['serial']==serial] if isinstance(serial,str) and serial.strip() else []
        if len(matches)!=1:raise ValueError('Selecione um RTL USB conectado, com serial único.')
        if any(r['serial']==serial for r in c['receivers']):raise ValueError('Receptor já cadastrado.')
        rid=max([next_id or 1,c.get('next_receiver_id',1)]+[r['id']+1 for r in c['receivers']])
        c['next_receiver_id']=rid+1
        r=dict(id=rid,serial=serial,model=matches[0]['model'],ppm=0,gain_db=28,gain_mode='manual',gain_min_db=15,gain_max_db=45,protocols=list(MODES))
        c['receivers'].append(band_candidate(r,data['ranges']))
    else:
        rid=data['id']
        if type(rid) is not int:raise ValueError('ID inválido.')
        r=next((r for r in c['receivers'] if r['id']==rid),None)
        if r is None:raise ValueError('Receptor não encontrado.')
        if action=='remove_receiver':
            c['next_receiver_id']=max([next_id or 1,c.get('next_receiver_id',1)]+[x['id']+1 for x in c['receivers']])
            c['receivers'].remove(r)
        elif action=='bands':
            c['receivers']=[band_candidate(r,data['ranges']) if x['id']==rid else x for x in c['receivers']]
        else:raise ValueError('Ação de receptor inválida.')
    prune_conflicts(c,data.get('confirm_conflicts'))
    return c

def authorization_candidate(cfg,data):
    if data.get('revision')!=authorization_revision(cfg):
        raise ValueError('As autorizações mudaram desde a abertura. Reabra a configuração.')
    if data.get('confirm_authorized') is not True:
        raise ValueError('Confirme que as frequências e intervalos são autorizados para gravação.')
    c=copy.deepcopy(cfg)
    for key,flag in AUTH_FLAGS.items():
        items=data.get(key);enabled=data.get(flag)
        if not isinstance(items,list) or len(items)>512 or type(enabled) is not bool:
            raise ValueError('Lista de autorizações ou ativação inválida (até 512 itens por lista).')
        if key=='authorized_fm_hz':
            if any(type(x) is not int or not 24_000_000<=x<=1_800_000_000 for x in items) or len(set(items))!=len(items):
                raise ValueError('Frequência FM inválida ou duplicada.')
        elif key=='digital_authorized':
            for x in items:
                if not isinstance(x,dict) or set(x)!= {'hz','mode'} or type(x['hz']) is not int or not 24_000_000<=x['hz']<=1_800_000_000 or not isinstance(x['mode'],str) or x['mode'] not in DIGITAL|{'auto'}:
                    raise ValueError('Canal digital inválido.')
            if len({x['hz'] for x in items})!=len(items):raise ValueError('Frequência digital duplicada.')
        else:
            keys={'receiver','start_hz','stop_hz'}|({'protocols'} if key=='automatic_digital_scopes' else set())
            for x in items:
                if not isinstance(x,dict) or set(x)!=keys or any(type(x[k]) is not int for k in ('receiver','start_hz','stop_hz')) or not 24_000_000<=x['start_hz']<x['stop_hz']<=1_800_000_000:
                    raise ValueError('Intervalo automático inválido.')
                if 'protocols' in x and (not isinstance(x['protocols'],list) or not x['protocols'] or any(not isinstance(m,str) or m not in DIGITAL for m in x['protocols']) or len(set(x['protocols']))!=len(x['protocols'])):
                    raise ValueError('Protocolos do intervalo digital inválidos.')
        if enabled and not items:raise ValueError(f'Cadastre ao menos uma autorização: {key}.')
        c[key]=copy.deepcopy(items);c[flag]=enabled
    conflicts=authorization_conflicts(c)
    if conflicts:raise ValueError('Autorizações incompatíveis: '+'; '.join(a['label'] for a in conflicts))
    return c
