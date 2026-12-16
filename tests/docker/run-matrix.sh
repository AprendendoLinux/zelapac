#!/bin/bash
# Uso: tests/docker/run-matrix.sh [imagem ...]   — constrói os pacotes e testa a migração em cada distribuição.
set -uo pipefail
cd "$(dirname "$0")/../.." || exit 1
./build.sh >/tmp/zelapac-build.log 2>&1 || { tail -30 /tmp/zelapac-build.log; exit 1; }
tests/docker/fetch-old.sh || exit 1
IMAGES=("$@")
[ ${#IMAGES[@]} -gt 0 ] || IMAGES=(debian:11 debian:12 debian:13 ubuntu:20.04 ubuntu:22.04 ubuntu:24.04 rockylinux:8 rockylinux:9 almalinux:10 oraclelinux:9)
fail=0
for img in "${IMAGES[@]}"; do
    log="/tmp/zelapac-${img//[:\/]/_}.log"
    if docker run --rm -v "$PWD":/work:ro "$img" bash /work/tests/docker/inside.sh > "$log" 2>&1; then
        echo "OK   $img"
    else
        echo "FAIL $img  (veja $log)"; tail -20 "$log"; fail=1
    fi
done
exit $fail
