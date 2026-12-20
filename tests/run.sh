#!/usr/bin/env bash
# Run the Python tests inside an image that has the same HA release family we deploy to.
set -euo pipefail
cd "$(dirname "$0")/.."
# Always build: Docker reuses its cache when nothing changed, and rebuilds when tests/docker changes.
docker build -q -t nhs-records-test tests/docker >/dev/null
exec docker run --rm -e PYTHONDONTWRITEBYTECODE=1 -v "$PWD":/repo -w /repo nhs-records-test python3 -m pytest -q -p no:cacheprovider "$@"
