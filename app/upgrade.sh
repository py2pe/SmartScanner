#!/bin/bash
set -euo pipefail
[[ $(id -u) == 0 ]] || { echo 'Execute como root.'; exit 1; }
cd "$(dirname "$0")"
base=/opt/sdr-smartscanner
prefix="$base/decoder-v094-5a241e3"
service=sdr-smartscanner
[[ -f "$base/data/config.json" && -d "$base/app" && -x "$base/venv/bin/python" ]] || { echo 'Instalação existente não encontrada.'; exit 1; }
grep -Fq 'v0.9.3 beta' "$base/app/web/index.html" || { echo 'Requer v0.9.3. Para alternar motores na v0.9.4, use switch_decoder.sh.'; exit 1; }
[[ ! -e "$base/decoder-current" && ! -L "$base/decoder-current" ]] || { echo 'Seleção de motor existente; nenhuma alteração.'; exit 1; }
systemctl is-active --quiet "$service" || { echo 'Inicie o serviço antes da atualização.'; exit 1; }
exec 8>"$base/.decoder-v094-upgrade.lock"; flock -n 8 || { echo 'Atualização em andamento.'; exit 1; }
bash build_decoder.sh
stamp=$(date +%Y%m%d-%H%M%S)
stage=$(mktemp -d "$base/.app-v094.XXXXXX")
backup="$base/app-backup-$stamp"
stopped=0
committed=0
cleanup(){
 rc=$?
 if (( ! committed && stopped )); then
  systemctl stop "$service" || true
  rm -f -- "$base/decoder-current"
  if [[ -d "$backup" ]]; then
   if [[ -d "$base/app" ]]; then mv "$base/app" "$base/app-failed-$stamp"; fi
   mv "$backup" "$base/app"
  fi
  systemctl start "$service" || echo 'ATENÇÃO: reinicie o serviço manualmente.' >&2
  echo 'Atualização não aplicada; serviço anterior restaurado.' >&2
 fi
 rm -rf -- "$stage"
 return "$rc"
}
trap cleanup EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
[[ ! -e "$backup" ]]
chmod 755 "$stage"
install -m 644 ./*.py config.json "$stage/"
install -d -m 755 "$stage/tests"
install -m 644 tests/*.py "$stage/tests/"
install -D -m 644 web/index.html "$stage/web/index.html"
chmod 755 "$stage/web"
runuser -u smartscanner -- "$base/venv/bin/python" "$stage/scanner.py" --data "$base/data" --check
(cd "$stage" && runuser -u smartscanner -- "$base/venv/bin/python" -m unittest discover -s tests -q)
echo 'Pausa temporária para teste DMR offline (sem USB ou banco real).'
stopped=1
systemctl stop "$service"
timeout -k 10s 120s runuser -u smartscanner -- "$base/venv/bin/python" "$stage/teste_multicanal.py" --groups 1 --decoder-prefix "$prefix"
mv "$base/app" "$backup"
mv "$stage" "$base/app"
ln -s "$prefix" "$base/decoder-current"
systemctl start "$service"
sleep 15
systemctl is-active --quiet "$service"
committed=1
echo "SmartScanner v0.9.4 atualizado. Backup: $backup"
echo 'Configuração, banco, gravações, usuários, faixas RF e motor antigo preservados.'
echo 'Para voltar ao motor antigo: bash switch_decoder.sh legacy'
systemctl status "$service" --no-pager -l
