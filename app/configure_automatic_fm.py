#!/usr/bin/env python3
"""Configure autonomous FM recording only in confirmed ranges, via SSH."""
from receiver_ranges import receiver_ranges, contains, contains_interval, recording_protocols_for_interval
import argparse,json,os,pathlib,subprocess,tempfile
from fm_discovery import defaults,validate_fm_auto
p=argparse.ArgumentParser()
g=p.add_mutually_exclusive_group(required=True)
g.add_argument('--all-configured-ranges',action='store_true')
g.add_argument('--scope',action='append',help='ID:INICIO_HZ:FIM_HZ; repetível')
g.add_argument('--disable',action='store_true')
p.add_argument('--confirm-authorized',action='store_true')
a=p.parse_args()
if os.geteuid()!=0:p.error('Execute como root via SSH.')
if not a.disable and not a.confirm_authorized:p.error('Confirme os intervalos autorizados para gravação.')
if subprocess.run(['systemctl','is-active','--quiet','sdr-smartscanner']).returncode==0:p.error('Pare o serviço antes de alterar a configuração.')
path=pathlib.Path('/opt/sdr-smartscanner/data/config.json')
st=path.stat();cfg=json.loads(path.read_text());defaults(cfg)
if a.disable:cfg['automatic_fm_enabled']=False
else:
    if a.all_configured_ranges:
        ranges=[(r['id'],lo,hi) for r in cfg['receivers'] for lo,hi in receiver_ranges(r) if 'fm' in recording_protocols_for_interval(r,lo,hi)]
    else:
        try:ranges=[tuple(map(int,s.split(':'))) for s in a.scope]
        except ValueError:p.error('Use ID:INICIO_HZ:FIM_HZ')
    if not ranges or any(len(x)!=3 for x in ranges):p.error('Sem intervalos FM válidos')
    cfg.update(automatic_fm_enabled=True,automatic_fm_scopes=[dict(receiver=i,start_hz=lo,stop_hz=hi) for i,lo,hi in ranges])
    cfg['fm_backend']='dsd-neo'
    cfg['settle_ms']=max(100,cfg['settle_ms'])
validate_fm_auto(cfg)
fd,tmp=tempfile.mkstemp(dir=path.parent)
try:
    os.fchmod(fd,st.st_mode&0o777);os.fchown(fd,st.st_uid,st.st_gid)
    with os.fdopen(fd,'w') as f:json.dump(cfg,f,indent=2);f.write('\n')
    os.replace(tmp,path)
finally:
    if os.path.exists(tmp):os.unlink(tmp)
print('FM automático:',cfg['automatic_fm_enabled'],'| motor:',cfg['fm_backend'])
for s in cfg['automatic_fm_scopes']:print('RTL',s['receiver'],s['start_hz'],s['stop_hz'])
