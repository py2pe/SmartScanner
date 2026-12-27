#!/usr/bin/env python3
"""Explicit opt-in for authorized channels, run while service stopped."""
import argparse,json,os,pathlib,tempfile
from digital import MODES,validate_digital
p=argparse.ArgumentParser()
p.add_argument('hz',type=int)
p.add_argument('mode',choices=MODES)
p.add_argument('--confirm-authorized',action='store_true',required=True)
a=p.parse_args()
path=pathlib.Path('/opt/sdr-smartscanner/data/config.json')
cfg=json.loads(path.read_text())
old=path.stat()
cfg['digital_enabled']=True
cfg['digital_authorized']=[x for x in cfg.get('digital_authorized',[]) if x['hz']!=a.hz]+[{'hz':a.hz,'mode':a.mode}]
validate_digital(cfg)
with tempfile.NamedTemporaryFile(mode='w',dir=path.parent,delete=False) as f:
    name=f.name
    json.dump(cfg,f,indent=2);f.write('\n')
try:
    os.chmod(name,old.st_mode & 0o777)
    os.chown(name,old.st_uid,old.st_gid)
    os.replace(name,path)
finally:
    if os.path.exists(name):os.unlink(name)
print('Frequência autorizada cadastrada:',a.hz,a.mode)
