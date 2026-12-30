#!/usr/bin/env python3
"""Configure explicitly authorized digital ranges while service is stopped."""
from receiver_ranges import receiver_ranges, contains, contains_interval, recording_protocols_for_interval
import argparse,json,os,pathlib,tempfile,subprocess
from auto_digital import PROTOCOLS,validate_auto

p=argparse.ArgumentParser()
g=p.add_mutually_exclusive_group(required=True)
g.add_argument('--all-configured-ranges',action='store_true',help='Usar faixa atual de cada RTL')
g.add_argument('--scope',action='append',help='ID:INICIO_HZ:FIM_HZ; pode repetir')
g.add_argument('--disable',action='store_true')
p.add_argument('--confirm-authorized',action='store_true')
a=p.parse_args()
if not a.disable and not a.confirm_authorized:
    p.error('Confirme que os intervalos são autorizados para gravação de voz clara.')
if subprocess.run(['systemctl','is-active','--quiet','sdr-smartscanner']).returncode==0:
    p.error('Pare o serviço antes de alterar a configuração.')
path=pathlib.Path('/opt/sdr-smartscanner/data/config.json')
old=path.stat();cfg=json.loads(path.read_text())
if a.disable:
    cfg['automatic_digital_enabled']=False
else:
    receivers={r['id']:r for r in cfg['receivers']}
    if a.all_configured_ranges:
        ranges=[(r['id'],lo,hi) for r in receivers.values() for lo,hi in receiver_ranges(r)]
    else:
        try:ranges=[tuple(map(int,s.split(':'))) for s in a.scope]
        except ValueError:p.error('Use ID:INICIO_HZ:FIM_HZ')
    scopes=[]
    for item in ranges:
        if len(item)!=3 or item[0] not in receivers:p.error('Intervalo ou RTL inválido')
        rid,lo,hi=item
        protos=sorted(PROTOCOLS.intersection(recording_protocols_for_interval(receivers[rid],lo,hi)))
        if protos:scopes.append(dict(receiver=rid,start_hz=lo,stop_hz=hi,protocols=protos))
    cfg.update(automatic_digital_enabled=True,automatic_digital_scopes=scopes)
    cfg.setdefault('automatic_probe_seconds',4)
    cfg.setdefault('automatic_retry_seconds',25)
validate_auto(cfg)
with tempfile.NamedTemporaryFile(mode='w',dir=path.parent,delete=False) as f:
    name=f.name;json.dump(cfg,f,indent=2);f.write('\n')
try:
    os.chmod(name,old.st_mode&0o777);os.chown(name,old.st_uid,old.st_gid)
    os.replace(name,path)
finally:
    if os.path.exists(name):os.unlink(name)
print('Descoberta digital automática:',cfg['automatic_digital_enabled'])
for s in cfg.get('automatic_digital_scopes',[]):
    print('RTL',s['receiver'],s['start_hz'],s['stop_hz'],','.join(s['protocols']))
