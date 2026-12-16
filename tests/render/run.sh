#!/bin/sh
# Renderiza os e-mails num Chromium em contêiner: capturas (desktop e celular) em tests/render/out/.
set -eu
DIR=$(cd "$(dirname "$0")" && pwd)
mkdir -p "$DIR/out"; rm -f "$DIR/out"/*.html "$DIR/out"/*.png
docker image inspect email-render:local >/dev/null 2>&1 || docker build -q -t email-render:local "$DIR"
python3 "$DIR/gen.py" "$DIR/out"
docker run --rm --ipc=host -v "$DIR":/work -w /work email-render:local python3 /work/shot.py
