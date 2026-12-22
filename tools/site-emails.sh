#!/bin/bash
# Atualiza as prévias dos e-mails do site (site/public/img/email-*.png) a partir dos modelos atuais.
# Rode depois de mudar qualquer e-mail e antes de publicar o site.
set -euo pipefail
cd "$(dirname "$0")/.." || exit 1
python3 tests/render/gen.py tests/render/out >/dev/null
tests/render/run.sh >/dev/null
for name in admin-critico cliente cliente-pendencias; do
    cp "tests/render/out/$name.desktop.png" "site/public/img/email-$name.png"
    cp "tests/render/out/$name.mobile.png" "site/public/img/email-$name-mobile.png"
done
echo "Prévias atualizadas em site/public/img/"
