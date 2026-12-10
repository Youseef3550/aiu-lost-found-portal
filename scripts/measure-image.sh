#!/usr/bin/env bash
# Measured comparison for the Docker quality improvements (R6 / research decision).
# Builds the naive baseline and the real image, prints size, and times a rebuild after a code-only change.
# Expected: the optimized image is several times smaller and the rebuild reuses the cached dependency layer.
set -euo pipefail
cd "$(dirname "$0")/.."
docker build -q -f docker/Dockerfile.naive -t lf-naive . >/dev/null
docker build -q -t lf-optimized . >/dev/null
echo "== Image sizes =="; docker images --format '{{.Repository}}:{{.Tag}}  {{.Size}}' | grep -E '^lf-(naive|optimized)'
echo "== Rebuild after touching app code (dependency cache test) =="
echo "# touch $(date +%s)" >> app/app.py
for f in "docker/Dockerfile.naive|lf-naive" "Dockerfile|lf-optimized"; do
  file=${f%|*}; tag=${f#*|}
  start=$(date +%s.%N); docker build -q -f "$file" -t "$tag" . >/dev/null; end=$(date +%s.%N)
  printf '%-12s %.1f s\n' "$tag" "$(echo "$end - $start" | bc)"
done
sed -i '$ d' app/app.py    # remove the marker line again
echo "Non-root check:"; docker run --rm --entrypoint id lf-optimized
