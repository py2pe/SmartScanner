#!/usr/bin/env python3
"""Run as root via SSH; passwords never appear in the shell command line."""
import argparse, getpass, grp, json, os, secrets, tempfile
from accounts import FILE, valid_username, hash_password
def main():
    p=argparse.ArgumentParser(description='Gerenciar contas de ouvintes SmartScanner (somente root)')
    p.add_argument('action',choices=['add','passwd','remove','list'])
    p.add_argument('username',nargs='?');a=p.parse_args()
    if os.geteuid()!=0:p.error('Execute como root via SSH.')
    if FILE.exists():
        data=json.loads(FILE.read_text())
        if not isinstance(data,dict):p.error('Arquivo inválido; não será sobrescrito.')
    else:data={}
    if a.action=='list':
        for name in sorted(data):print(name)
        return
    if not valid_username(a.username):p.error('Nome inválido (admin reservado).')
    if a.action=='add' and a.username in data:p.error('Conta já existe; use passwd.')
    if a.action in ('passwd','remove') and a.username not in data:p.error('Conta inexistente.')
    if a.action=='remove':del data[a.username]
    else:
        pw=getpass.getpass('Senha do ouvinte: ')
        if len(pw)<7 or len(pw)>256:p.error('Use de 7 a 256 caracteres.')
        if getpass.getpass('Repita a senha: ')!=pw:p.error('Senhas diferentes.')
        salt=secrets.token_bytes(16)
        data[a.username]={'salt':salt.hex(),'hash':hash_password(pw,salt)}
    gid=grp.getgrnam('smartscanner').gr_gid
    FILE.parent.mkdir(mode=0o750,parents=True,exist_ok=True)
    os.chown(FILE.parent,0,gid);os.chmod(FILE.parent,0o750)
    fd,tmp=tempfile.mkstemp(dir=FILE.parent)
    try:
        os.fchown(fd,0,gid);os.fchmod(fd,0o640)
        with os.fdopen(fd,'w') as f:json.dump(data,f,indent=2);f.write('\n')
        os.replace(tmp,FILE)
    finally:
        if os.path.exists(tmp):os.unlink(tmp)
    print('Conta de ouvinte atualizada.')
if __name__=='__main__':main()
