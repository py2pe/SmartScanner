#!/bin/bash
set -euo pipefail
[[ $(id -u) == 0 ]] || { echo 'Execute como root.'; exit 1; }
base=/opt/sdr-smartscanner
prefix="$base/decoder-v094-5a241e3"
link="$base/decoder-current"
service=sdr-smartscanner
grep -Eq 'v0\.9\.(4 beta|5 RC1)' "$base/app/web/index.html" || { echo 'Requer app v0.9.4.'; exit 1; }
exec 8>"$base/.decoder-v094-upgrade.lock"; flock -n 8 || { echo 'Atualização em andamento.'; exit 1; }
[[ ! -e "$link" || -L "$link" ]] || { echo 'Seleção não é link simbólico; abortando.'; exit 1; }
old=''
if [[ -L "$link" ]]; then old=$(readlink "$link"); fi
case "${1:-status}" in
 status) echo "Motor selecionado: ${old:-$base/decoder}"; exit 0;;
 legacy) desired='';target="$base/decoder";;
 new) desired="$prefix";target="$prefix"; [[ $(cat "$prefix/.smartscanner-build") == 5a241e390fb2e5828be04a3068a80881580c1422 ]];;
 *) echo 'Uso: bash switch_decoder.sh status|legacy|new'; exit 1;;
esac
for name in dsd-neo dsd-neo-smartscanner dsd-neo-smartscanner-meta; do
 [[ -x "$target/bin/$name" ]] || { echo "Motor ausente: $target/bin/$name"; exit 1; }
done
if [[ "$old" == "$desired" ]]; then echo 'Motor já selecionado.'; exit 0; fi
systemctl is-active --quiet "$service" || { echo 'Inicie o serviço antes de alternar.'; exit 1; }
apply_link(){ rm -f -- "$link"; if [[ -n "$1" ]]; then ln -s "$1" "$link"; fi; }
done_ok=0
rollback(){ rc=$?; if (( ! done_ok )); then systemctl stop "$service" || true; apply_link "$old"; systemctl start "$service"; echo 'Seleção anterior restaurada.'; fi; return "$rc"; }
trap rollback EXIT
trap 'exit 130' INT
trap 'exit 143' TERM
systemctl stop "$service"
apply_link "$desired"
systemctl start "$service"
sleep 15
systemctl is-active --quiet "$service"
done_ok=1
echo "Motor ativo: $target"
