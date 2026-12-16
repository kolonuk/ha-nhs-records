#!/usr/bin/env bash
# Run the Python tests inside an image that has the same HA release family we deploy to.
set -euo pipefail
cd "$(dirname "$0")/.."
docker image inspect nhs-records-test >/dev/null 2>&1 || docker build -q -t nhs-records-test tests/docker
exec docker run --rm -e PYTHONDONTWRITEBYTECODE=1 -v "$PWD":/repo -w /repo nhs-records-test python3 -m pytest -q -p no:cacheprovider "$@"
