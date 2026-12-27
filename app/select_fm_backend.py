#!/usr/bin/env python3
"""Select FM engine without touching the automatic digital scopes or other settings."""
from decoder_paths import decoder_bin
import argparse,json,os,pathlib,tempfile,subprocess,shutil
p=argparse.ArgumentParser();p.add_argument('backend',choices=['rtl_fm','dsd-neo']);a=p.parse_args()
if subprocess.run(['systemctl','is-active','--quiet','sdr-smartscanner']).returncode==0:
    p.error('Pare o serviço antes de alterar a configuração.')
path=pathlib.Path('/opt/sdr-smartscanner/data/config.json')
if a.backend=='dsd-neo' and not (decoder_bin(path.parent.parent)/'dsd-neo').is_file():
    p.error('DSD-neo original ausente')
if a.backend=='rtl_fm' and not shutil.which('rtl_fm'):p.error('rtl_fm ausente')
old=path.stat();cfg=json.loads(path.read_text());cfg['fm_backend']=a.backend
with tempfile.NamedTemporaryFile(mode='w',dir=path.parent,delete=False) as f:
    name=f.name;json.dump(cfg,f,indent=2);f.write('\n')
try:
    os.chmod(name,old.st_mode&0o777);os.chown(name,old.st_uid,old.st_gid)
    os.replace(name,path)
finally:
    if os.path.exists(name):os.unlink(name)
print('Motor FM selecionado:',a.backend)
