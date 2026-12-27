#!/bin/bash
set -euo pipefail
[[ $# == 2 && "$2" == --confirm-replace ]] || { echo 'Uso: bash restore.sh /caminho/backup.tar.gz --confirm-replace';exit 2; }
exec python3 "$(dirname "$0")/recovery.py" restore "$1" "$2"
