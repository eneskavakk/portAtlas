#!/usr/bin/env bash
# Her çalıştırmada ayrı bir yerel demo. Kayıtlı hedefleri yüklemez.
set -euo pipefail
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
  echo "README.md içindeki sanal ortam kurulumunu tamamlayın."
  exit 1
fi
mkdir -p tmp
demo_dir=$(mktemp -d "$PWD/tmp/network-demo.XXXXXX")
export PORTATLAS_DB="$demo_dir/demo.db"
export PORTATLAS_SCHEDULER=false
export PORTATLAS_PORT="${PORTATLAS_PORT:-8127}"
.venv/bin/python -m scripts.network_demo --db "$PORTATLAS_DB"
echo "http://127.0.0.1:$PORTATLAS_PORT/#topology"
echo "http://127.0.0.1:$PORTATLAS_PORT/#health"
echo "Demo veritabanı: $PORTATLAS_DB"
exec ./run.sh
