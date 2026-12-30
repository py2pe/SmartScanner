"""USB inventory and initial explicit, receive-only configuration."""
import argparse
import decimal
import json
import pathlib
import os
import re
import tempfile
import subprocess
from receiver_ranges import receiver_ranges, has_recording_mode, PROTOCOLS

def inventory(root=pathlib.Path('/sys/bus/usb/devices')):
    def read(p):
        try:return p.read_text().strip()
        except OSError:return ''
    result=[]
    for device in sorted(root.glob('*')):
        if read(device/'idVendor').lower()!='0bda' or read(device/'idProduct').lower() not in ('2832','2838'):
            continue
        serial=read(device/'serial')
        result.append(dict(serial=serial,model=read(device/'product') or 'RTL-SDR',manufacturer=read(device/'manufacturer'),usb_path=device.name))
    return result

def parse_bands(value):
    bands=[]
    number=r'\d+(?:[.,]\d{1,6})?'
    pattern=re.compile(rf'({number})\s*-\s*({number})(?=[,;\s]|$)')
    value=value.strip()
    pos=0
    while pos<len(value):
        match=pattern.match(value,pos)
        if not match:raise ValueError('Use MHz no formato 148-174,430-440 (vírgula, ponto e vírgula ou nova linha)')
        lo,hi=(int(decimal.Decimal(n.replace(',','.'))*1_000_000) for n in match.groups())
        bands.append(dict(start_hz=lo,stop_hz=hi))
        pos=match.end()
        if pos<len(value):
            sep=re.match(r'[,;\s]+',value[pos:])
            if not sep:raise ValueError('Separador inválido')
            pos+=sep.end()
            if pos==len(value):raise ValueError('Faixa ausente após separador')
    receiver_ranges({'ranges':bands})
    return bands

def initial_plan(devices,ask=input):
    configured=[]
    for dev in devices:
        serial=dev['serial']
        if not serial or sum(d['serial']==serial for d in devices)>1:
            print(f"Ignorando USB {dev['usb_path']}: serial ausente ou duplicado. Configure seriais únicos antes de usar.")
            continue
        while True:
            response=ask(f"{dev['model']} [serial {serial}] — faixas MHz (ex. 148-174;430-440), Enter para não usar: ").strip()
            if not response:break
            try:bands=parse_bands(response)
            except ValueError as e:print(e);continue
            configured.append(dict(id=len(configured)+1,serial=serial,model=dev['model'],ranges=bands,ppm=0,
                                   gain_db=28,gain_mode='manual',gain_min_db=15,gain_max_db=45,
                                   protocols=['fm','dmr','p25','p25p2','nxdn','tetra']))
            break
    return configured

def write_config(path,cfg):
    st=path.stat()
    fd,tmp=tempfile.mkstemp(dir=path.parent)
    try:
        os.fchmod(fd,st.st_mode&0o777);os.fchown(fd,st.st_uid,st.st_gid)
        with os.fdopen(fd,'w') as f:json.dump(cfg,f,indent=2);f.write('\n')
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)

def main():
    p=argparse.ArgumentParser()
    g=p.add_mutually_exclusive_group(required=True)
    g.add_argument('--list',action='store_true');g.add_argument('--initial',action='store_true')
    p.add_argument('--config',type=pathlib.Path,default=pathlib.Path('/opt/sdr-smartscanner/data/config.json'))
    a=p.parse_args()
    devices=inventory()
    if a.list:
        print(json.dumps(devices,indent=2,ensure_ascii=False));return
    if os.geteuid()!=0:p.error('Execute como root.')
    if subprocess.run(['systemctl','is-active','--quiet','sdr-smartscanner']).returncode==0:p.error('Pare o serviço.')
    cfg=json.loads(a.config.read_text())
    if has_recording_mode(cfg,PROTOCOLS) or any(cfg.get(k) for k in ('recording_enabled','digital_enabled','automatic_fm_enabled','automatic_digital_enabled',
                                 'authorized_fm_hz','digital_authorized','automatic_fm_scopes','automatic_digital_scopes')):
        p.error('Configuração já possui autorizações. Não redefina receptores sem revisão manual dos escopos.')
    if devices:
        print('Configure apenas faixas de recepção permitida. Nenhuma gravação será habilitada.')
        receivers=initial_plan(devices)
    else:
        print('Nenhum RTL-SDR compatível detectado. Configure depois de conectar o USB.')
        receivers=[]
    cfg['receivers']=receivers
    write_config(a.config,cfg)
    print(f'{len(receivers)} receptor(es) configurado(s).')
if __name__=='__main__':main()
