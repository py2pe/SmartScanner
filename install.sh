#!/bin/bash
# Fresh install only; no existing instance is overwritten.
set -euo pipefail
[[ $(id -u) == 0 ]] || { echo 'Execute como root.'; exit 1; }
cd "$(dirname "$0")"; root=$PWD
base=/opt/sdr-smartscanner
bind=auto
port=5000
jobs=2
while (($#)); do
 case "$1" in
 --lan) bind=auto;;
 --local) bind=127.0.0.1;;
 --bind) shift; [[ -n ${1:-} ]] || { echo "Informe IPv4 privado."; exit 2; }; bind=$1;;
 --port) shift; [[ ${1:-} =~ ^[0-9]{4,5}$ ]] && ((10#$1>=1024 && 10#$1<=65535)) || { echo "Porta: 1024–65535."; exit 2; }; port=$((10#$1));;
 --jobs) shift; [[ ${1:-} =~ ^[1-4]$ ]] || { echo 'Jobs: 1 a 4.'; exit 2; }; jobs=$1;;
 --help) echo 'sudo bash install.sh [--lan|--local|--bind IP_PRIVADO] [--port 1024..65535] [--jobs 1..4]'; exit 0;;
 *) echo "Opção inválida: $1"; exit 2;;
 esac
 shift
done
source /etc/os-release
[[ "$ID" == debian && "$VERSION_ID" == 13 && $(dpkg --print-architecture) == amd64 ]] || { echo 'Requer Debian 13 amd64.'; exit 1; }
[[ -t 0 ]] || { echo 'Execute num terminal interativo para criar a senha admin.'; exit 1; }
if [[ -e "$base" || -L "$base" || -e /etc/systemd/system/sdr-smartscanner.service || -d /etc/sdr-smartscanner ]] || systemctl is-active --quiet sdr-smartscanner; then
 echo 'Instalação ou arquivos anteriores detectados. Não sobrescreve instalações existentes.'; exit 1
fi
# Dependencies installed from Debian repositories, no global upgrade.
mapfile -t packages < "$root/dependencies.txt"
apt-get update
apt-get install -y --no-install-recommends "${packages[@]}"
python3 -c 'import sys;assert sys.version_info[:2]==(3,13),sys.version'
if [[ "$bind" == auto ]]; then
 bind=$(python3 "$root/app/network_setup.py")
else
 bind=$(python3 "$root/app/network_setup.py" --bind "$bind")
fi
echo "Endereço inicial: http://$bind:$port (LAN confiável; HTTP, sem exposição externa)."
if systemd-detect-virt --quiet; then
 echo 'Ambiente virtual detectado: no VirtualBox use controlador USB xHCI (USB 3.0) e passthrough do RTL.'
fi
getent group smartscanner >/dev/null || groupadd --system smartscanner
if ! getent passwd smartscanner >/dev/null; then useradd --system --gid smartscanner --home-dir "$base" --shell /usr/sbin/nologin smartscanner;fi
install -d -m 755 "$base"
trap 'rc=$?; if ((rc)); then echo "Instalação não concluída. Serviço não iniciado. Preserve $base para diagnóstico; não apague dados sem verificar." >&2; fi' EXIT
python3 -m venv --system-site-packages "$base/venv"
"$base/venv/bin/pip" install --no-deps --require-hashes -r "$root/requirements.txt"
JOBS="$jobs" bash "$root/app/build_decoder.sh" --fresh
prefix="$base/decoder-v094-5a241e3"
source_dir=$(cat "$prefix/.smartscanner-source")
[[ -f "$source_dir/tests/fixtures/iq/dmr_voice_synth.iq.json" && -f "$source_dir/tests/fixtures/iq/dmr_voice_synth.iq" ]]
ln -s "$source_dir" "$base/decoder-src/dsd-neo"
ln -s "$prefix" "$base/decoder"
install -d -m 755 "$base/app" "$base/app/web" "$base/app/tests"
install -m 644 "$root/app/"*.py "$root/app/config.json" "$base/app/"
install -m 644 "$root/app/web/index.html" "$base/app/web/"
install -m 644 "$root/app/tests/"*.py "$base/app/tests/"
install -m 755 "$root/backup.sh" "$root/restore.sh" "$base/"
install -m 644 "$root/recovery.py" "$base/"
install -m 755 "$root/app/switch_decoder.sh" "$base/app/"
"$base/venv/bin/python" -c 'import numpy, scipy, webrtcvad; assert isinstance(webrtcvad.Vad(3).is_speech(bytes(320),16000),bool)'
(cd "$base/app" && runuser -u smartscanner -- "$base/venv/bin/python" -m unittest discover -s tests -q)
(cd "$root" && python3 -m unittest test_recovery -q)
echo 'Teste offline de quatro canais DMR (sem USB).'
timeout -k 10s 120s runuser -u smartscanner -- "$base/venv/bin/python" "$base/app/teste_multicanal.py" --groups 1
install -d -m 750 -o smartscanner -g smartscanner "$base/data" "$base/data/recordings"
install -d -m 750 -o root -g smartscanner /etc/sdr-smartscanner
# Prompt for the admin password without printing or putting it in command history.
python3 - "$base/data" "$root/app/config.json" "$bind" "$port" <<'PY'
import getpass,os,json,pathlib,re,sys,pwd,grp
d=pathlib.Path(sys.argv[1]); cfg=json.loads(pathlib.Path(sys.argv[2]).read_text())
while True:
    pw=getpass.getpass('Crie uma senha para admin (12+ caracteres, letras/números/símbolos ASCII): ')
    if not re.fullmatch(r'[A-Za-z0-9!@#%+_.:\-]{12,128}',pw):
        print('Use de 12 a 128 caracteres: letras, números ou !@#%+_.:-');continue
    if pw!=getpass.getpass('Repita a senha: '):print('Senhas diferentes.');continue
    break
env=d/'server.env'
fd=os.open(env,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
with os.fdopen(fd,'w') as f:f.write('SMARTSCANNER_PASSWORD='+pw+'\n')
cfg['bind']=sys.argv[3];cfg['port']=int(sys.argv[4]);cfg['fm_backend']='dsd-neo'
cfg['multichannel_enabled']=False;cfg['max_channels_per_rtl']=4;cfg['slot_blacklist']=[]
# Web-first setup: no placeholder devices and no recording permission.
cfg['receivers']=[]
p=d/'config.json';p.write_text(json.dumps(cfg,indent=2)+'\n')
os.chown(p,pwd.getpwnam('smartscanner').pw_uid,grp.getgrnam('smartscanner').gr_gid);os.chmod(p,0o640)
PY
echo "Receptores USB detectados (cadastre os desejados pela web após iniciar):"
python3 "$base/app/receiver_setup.py" --list
runuser -u smartscanner -- "$base/venv/bin/python" "$base/app/scanner.py" --data "$base/data" --check
install -m 644 "$root/99-smartscanner-rtl.rules" /etc/udev/rules.d/
udevadm control --reload-rules
for product in 2832 2838; do udevadm trigger --subsystem-match=usb --attr-match=idVendor=0bda --attr-match=idProduct="$product";done
udevadm settle
install -m 644 "$root/sdr-smartscanner.service" /etc/systemd/system/
systemctl daemon-reload
echo 'SmartScanner by Junior v1.0.0 instalado, ainda não iniciado.'
echo 'Gravações desabilitadas. Após iniciar, clique em Adicionar receptor USB e configure faixas, protocolos e gravação na mesma tela.'
echo 'Para revisar os dispositivos sem gravação: python3 /opt/sdr-smartscanner/app/receiver_setup.py --list'
echo 'Comando de início: systemctl enable --now sdr-smartscanner'
echo "URL: http://$bind:$port — usuário: admin (senha definida durante instalação)."
echo "Acesso HTTPS/VPN é recomendado em redes não confiáveis; não redirecione esta porta na internet."
