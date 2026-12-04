#!/usr/bin/env bash
# Envoltorio Linux/macOS. Todo el trabajo real lo hace mirror.py (multiplataforma).
#   ./mirror.sh                       -> copia en ./coolstar-offline
#   ./mirror.sh --workdir ~/coolstar  -> otra carpeta
#   ./mirror.sh --dry-run             -> ver el comando wget exacto
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PY="$(command -v python3 || command -v python || true)"
if [ -z "$PY" ]; then
  echo "Falta Python 3. Instálalo: sudo apt install python3 / brew install python" >&2
  exit 2
fi
exec "$PY" "$HERE/mirror.py" "$@"
