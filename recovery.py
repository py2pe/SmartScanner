#!/usr/bin/env python3
"""Cold, private backups and validated restoration for SmartScanner."""
import argparse,contextlib,datetime,grp,io,json,os,pathlib,pwd,shutil,sqlite3,subprocess,tarfile,tempfile
BASE=pathlib.Path('/opt/sdr-smartscanner')
ACCOUNT=pathlib.Path('/etc/sdr-smartscanner/listeners.json')
SERVICE='sdr-smartscanner'
def run(*args):subprocess.run(args,check=True)
@contextlib.contextmanager
def stopped():
    active=subprocess.run(['systemctl','is-active','--quiet',SERVICE]).returncode==0
    if active:run('systemctl','stop',SERVICE)
    try:yield
    finally:
        if active:run('systemctl','start',SERVICE)
def check_data(d):
    for name in ('config.json','server.env'):
        if not (d/name).is_file():raise ValueError('Falta '+name)
    json.loads((d/'config.json').read_text())
    db=d/'scanner.sqlite3'
    if db.exists():
        with sqlite3.connect(db.as_uri()+"?mode=ro",uri=True) as c:
            if c.execute('PRAGMA quick_check').fetchall()!=[('ok',)]:raise ValueError('Banco SQLite não passou no quick_check.')
def safe_member(m):
    if not (m.isfile() or m.isdir()):raise ValueError('Arquivo especial ou link não suportado: '+m.name)
    return m
def backup(dest):
    d=BASE/'data';dest=dest.resolve()
    if dest.is_relative_to(d.resolve()) or dest.exists():raise ValueError('Destino deve ser novo e fora de data/.')
    if not dest.parent.is_dir():raise ValueError('Diretório de destino inexistente.')
    fd,tmp=tempfile.mkstemp(prefix='.smartscanner-',dir=dest.parent);os.close(fd)
    try:
        with stopped():
            check_data(d)
            with tarfile.open(tmp,'w:gz') as t:
                t.add(d,arcname='data',filter=safe_member)
                if ACCOUNT.exists():t.add(ACCOUNT,arcname='listeners.json',filter=safe_member)
                manifest=json.dumps({'format':1,'application':'SmartScanner by Junior','created':datetime.datetime.now().astimezone().isoformat(),'includes_audio':True}).encode()
                info=tarfile.TarInfo('manifest.json');info.size=len(manifest);info.mode=0o600;t.addfile(info,io.BytesIO(manifest))
        os.chmod(tmp,0o600)
        # Publish without overwriting any previous copy.
        os.link(tmp,dest);print('Backup concluído:',dest)
    finally:pathlib.Path(tmp).unlink(missing_ok=True)
def extract_checked(archive,stage):
    with tarfile.open(archive,'r:gz') as t:
        members=t.getmembers();seen=set()
        for m in members:
            p=pathlib.PurePosixPath(m.name)
            if p.is_absolute() or '..' in p.parts or not p.parts or str(p)!=m.name.rstrip('/') or p in seen:
                raise ValueError('Caminho não permitido no backup: '+m.name)
            seen.add(p)
            if p.parts[0]!='data' and str(p) not in ('listeners.json','manifest.json'):
                raise ValueError('Entrada inesperada: '+m.name)
            safe_member(m)
        t.extractall(stage,filter='data')
    meta=json.loads((stage/'manifest.json').read_text())
    if meta.get('format')!=1 or not meta.get('includes_audio'):raise ValueError('Formato de backup incompatível.')
    check_data(stage/'data')
    if (stage/'listeners.json').exists() and not isinstance(json.loads((stage/'listeners.json').read_text()),dict):
        raise ValueError('Arquivo de ouvintes inválido.')
def restore(source):
    if not (BASE/'app/scanner.py').is_file() or not (BASE/'venv/bin/python').exists():
        raise ValueError('Instale o SmartScanner antes de restaurar.')
    uid=pwd.getpwnam('smartscanner').pw_uid;gid=grp.getgrnam('smartscanner').gr_gid
    stamp=datetime.datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+str(os.getpid())
    with tempfile.TemporaryDirectory(prefix='.restore-',dir=BASE) as tmp:
        stage=pathlib.Path(tmp);os.chmod(stage,0o755)
        extract_checked(source,stage)
        new=stage/'data'
        for p in [new,*new.rglob('*')]:
            os.chown(p,uid,gid);os.chmod(p,0o750 if p.is_dir() else 0o640)
        os.chown(new/'server.env',0,0);os.chmod(new/'server.env',0o600)
        run('runuser','-u','smartscanner','--',str(BASE/'venv/bin/python'),str(BASE/'app/scanner.py'),'--data',str(new),'--check')
        old=BASE/('data-before-restore-'+stamp)
        old_account=ACCOUNT.with_name('listeners-before-restore-'+stamp+'.json')
        ACCOUNT.parent.mkdir(mode=0o750,parents=True,exist_ok=True);os.chown(ACCOUNT.parent,0,gid);os.chmod(ACCOUNT.parent,0o750)
        with stopped():
            moved_data=False;moved_account=False;new_data=False;new_account=False
            try:
                if (BASE/'data').exists():os.rename(BASE/'data',old);moved_data=True
                os.rename(new,BASE/'data');new_data=True
                if ACCOUNT.exists():os.rename(ACCOUNT,old_account);moved_account=True
                if (stage/'listeners.json').exists():
                    fd,temp=tempfile.mkstemp(prefix='.listeners-',dir=ACCOUNT.parent)
                    try:
                        os.fchown(fd,0,gid);os.fchmod(fd,0o640)
                        with os.fdopen(fd,'wb') as f:f.write((stage/'listeners.json').read_bytes())
                        os.replace(temp,ACCOUNT);new_account=True
                    finally:pathlib.Path(temp).unlink(missing_ok=True)
            except Exception:
                if new_account:ACCOUNT.unlink(missing_ok=True)
                if moved_account:os.rename(old_account,ACCOUNT)
                if new_data:os.rename(BASE/'data',new)
                if moved_data:os.rename(old,BASE/'data')
                raise
        print('Restauração concluída. Confira seriais, faixas e permissões antes de iniciar.')
        if moved_data:print('Dados anteriores preservados em:',old)
        if moved_account:print('Contas anteriores preservadas em:',old_account)
def main():
    p=argparse.ArgumentParser();p.add_argument('action',choices=['backup','restore']);p.add_argument('file',type=pathlib.Path);p.add_argument('--confirm-replace',action='store_true');a=p.parse_args()
    if os.geteuid()!=0:p.error('Execute via SSH como root.')
    if a.action=='backup':backup(a.file)
    else:
        if not a.confirm_replace:p.error('Restauração substitui o conjunto de dados ativo; use --confirm-replace.')
        restore(a.file.resolve())
if __name__=='__main__':main()
