#!/bin/sh
# Renderiza o card (1200x630) num Chromium em contêiner e grava em public/img/.
set -eu
DIR=$(cd "$(dirname "$0")" && pwd)
docker image inspect email-render:local >/dev/null 2>&1 || docker build -q -t email-render:local "$DIR/../../tests/render"
docker run --rm -v "$DIR":/card:ro -v "$DIR/../public/img":/out email-render:local python3 /card/render.py
ls -l "$DIR/../public/img/card.png" "$DIR/../public/img/card.jpg"
