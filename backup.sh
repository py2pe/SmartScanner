#!/bin/bash
set -euo pipefail
[[ $# == 1 ]] || { echo 'Uso: bash backup.sh /caminho/novo-backup.tar.gz';exit 2; }
exec python3 "$(dirname "$0")/recovery.py" backup "$1"
