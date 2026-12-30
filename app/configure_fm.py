#!/usr/bin/env python3
"""Configure the validated FM path for explicitly authorized channels."""
from receiver_ranges import receiver_ranges, contains, contains_interval, recording_protocols_for_interval
import argparse,json,os,pathlib,subprocess,tempfile
p=argparse.ArgumentParser()
p.add_argument('hz',type=int,nargs='*')
p.add_argument('--confirm-authorized',action='store_true')
p.add_argument('--disable',action='store_true')
a=p.parse_args()
if os.geteuid()!=0:p.error('Execute como root via SSH.')
if subprocess.run(['systemctl','is-active','--quiet','sdr-smartscanner']).returncode==0:p.error('Pare o serviço antes de editar.')
if not a.disable and (not a.hz or not a.confirm_authorized):p.error('Informe frequências em Hz e --confirm-authorized.')
path=pathlib.Path('/opt/sdr-smartscanner/data/config.json');st=path.stat();cfg=json.loads(path.read_text())
for hz in a.hz:
    if not any('fm' in recording_protocols_for_interval(r,hz) for r in cfg['receivers']):p.error(f'{hz} fora das faixas FM.')
cfg['recording_enabled']=not a.disable
cfg['authorized_fm_hz']=[] if a.disable else sorted(set(a.hz))
fd,tmp=tempfile.mkstemp(dir=path.parent)
try:
    os.fchmod(fd,st.st_mode&0o777);os.fchown(fd,st.st_uid,st.st_gid)
    with os.fdopen(fd,'w') as f:json.dump(cfg,f,indent=2);f.write('\n')
    os.replace(tmp,path)
finally:
    if os.path.exists(tmp):os.unlink(tmp)
print('FM:',cfg['recording_enabled'],cfg['authorized_fm_hz'])
