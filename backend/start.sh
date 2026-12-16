#!/usr/bin/env bash
set -euo pipefail

DATASET_DIR="${SPEND_DATASET_DIR:-/app/dataset}"
TRACES_DIR="${SPEND_TRACES_DIR:-/app/traces}"
UPLOADS_DIR="${SPEND_UPLOADS_DIR:-/app/uploads}"
CACHE_DIR="$(dirname "${SPEND_CACHE_PATH:-/app/cache/creative_cache.json}")"

mkdir -p "$DATASET_DIR" "$TRACES_DIR" "$UPLOADS_DIR" "$CACHE_DIR"

if [ -z "$(ls -A "$DATASET_DIR" 2>/dev/null)" ]; then
  echo "Dataset directory $DATASET_DIR is empty; seeding synthetic demo data..."
  python3 scripts/seed_demo_data.py --output-dir "$DATASET_DIR"
fi

exec uvicorn backend.api.app:app \
  --host 0.0.0.0 \
  --port "${PORT:-8000}" \
  --proxy-headers \
  --forwarded-allow-ips="*"
