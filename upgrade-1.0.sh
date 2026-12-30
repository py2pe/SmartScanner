#!/bin/bash
# Upgrade of existing v0.9.4 / v0.9.5 RC1–RC3. Existing pinned engines and data stay in place.
set -euo pipefail
[[ $(id -u) == 0 ]] || { echo 'Execute como root.'; exit 1; }
cd "$(dirname "$0")"; source_dir=$PWD
base=/opt/sdr-smartscanner
service=sdr-smartscanner
[[ -d "$base/app" && -f "$base/data/config.json" && -x "$base/venv/bin/python" ]] || { echo 'Instalação SmartScanner não encontrada.'; exit 1; }
grep -Eq 'v0\.9\.(4 beta|5 RC[123])' "$base/app/web/index.html" || { echo 'Requer v0.9.4 beta ou v0.9.5 RC1–RC3.'; exit 1; }
systemctl is-active --quiet "$service" || { echo 'Inicie a versão anterior antes da atualização.'; exit 1; }
exec 8>"$base/.upgrade-095.lock"; flock -n 8 || { echo 'Atualização já em andamento.'; exit 1; }
stamp=$(date +%Y%m%d-%H%M%S)
stage=$(mktemp -d "$base/.app-v100.XXXXXX")
backup="$base/app-backup-pre100-$stamp"
config_backup="$base/data/config.json.pre100-$stamp"
stopped=0
committed=0
cleanup(){
 rc=$?
 if (( ! committed && stopped )); then
  systemctl stop "$service" || true
  if [[ -d "$backup" ]]; then
   if [[ -d "$base/app" ]]; then mv "$base/app" "$base/app-failed-v100-$stamp"; fi
   mv "$backup" "$base/app"
  fi
  if [[ -f "$config_backup" ]]; then cp -a "$config_backup" "$base/data/config.json"; fi
  systemctl start "$service" || echo 'ATENÇÃO: reinicie o serviço anterior manualmente.' >&2
  echo 'Atualização interrompida; rollback automático tentado.' >&2
 fi
 if [[ -d "$stage" ]]; then rm -rf -- "$stage"; fi
 return "$rc"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
[[ ! -e "$backup" && ! -e "$config_backup" ]]
chmod 755 "$stage"
install -m 644 "$source_dir/app/"*.py "$source_dir/app/config.json" "$stage/"
install -d -m 755 "$stage/web" "$stage/tests"
install -m 644 "$source_dir/app/web/index.html" "$stage/web/"
install -m 644 "$source_dir/app/tests/"*.py "$stage/tests/"
install -m 755 "$source_dir/app/switch_decoder.sh" "$stage/"
echo 'Validando configuração existente e executando regressão em diretórios temporários.'
runuser -u smartscanner -- "$base/venv/bin/python" "$stage/scanner.py" --data "$base/data" --check
(cd "$stage" && runuser -u smartscanner -- "$base/venv/bin/python" -m unittest discover -s tests -q)
(cd "$source_dir" && python3 -m unittest test_recovery -q)
stopped=1
systemctl stop "$service"
cp -a "$base/data/config.json" "$config_backup"
# Check again after stopping in case an administrator edited the running configuration.
runuser -u smartscanner -- "$base/venv/bin/python" "$stage/scanner.py" --data "$base/data" --check
echo 'Teste DMR offline com os motores já homologados; sem USB e sem gravações reais.'
timeout -k 10s 120s runuser -u smartscanner -- "$base/venv/bin/python" "$stage/teste_multicanal.py" --groups 1
mv "$base/app" "$backup"
mv "$stage" "$base/app"
systemctl start "$service"
sleep 15
systemctl is-active --quiet "$service"
committed=1
echo "SmartScanner v1.0.0 — atualização aplicada. Backup app: $backup"
echo "Backup config: $config_backup"
echo 'Banco, gravações, usuários, seriais, autorizações e motor foram preservados. Teste a interface e o RF.'
systemctl status "$service" --no-pager -l
