#!/bin/bash
# Publica a versão atual nos repositórios APT e DNF (branch "repo" do GitHub).
#   tools/publish.sh --init     cria a chave de assinatura (uma única vez)
#   tools/publish.sh            compila, assina, faz commit e push da branch repo
#   tools/publish.sh --no-push  idem, sem enviar
# A chave privada fica FORA do repositório: $ZELAPAC_GPG_HOME (padrão: ~/zelapac-gpg). Faça backup dela.
set -euo pipefail
cd "$(dirname "$0")/.." || exit 1
KEYS=${ZELAPAC_GPG_HOME:-$HOME/zelapac-gpg}
BASE_URL=${BASE_URL:-https://raw.githubusercontent.com/AprendendoLinux/zelapac/repo}
docker build -q -t zelapac-tools tools >/dev/null

if [ "${1:-}" = --init ]; then
    [ ! -e "$KEYS" ] || { echo "$KEYS já existe; não vou sobrescrever a chave." >&2; exit 1; }
    install -d -m 0700 "$KEYS"
    docker run --rm -v "$KEYS":/keys -e GNUPGHOME=/keys zelapac-tools \
        gpg --batch --passphrase '' --quick-generate-key 'Zelapac (repositorio de pacotes) <henrique@henrique.tec.br>' rsa4096 sign never
    echo "Chave criada em $KEYS"
    exit 0
fi
[ -d "$KEYS" ] || { echo "Sem chave em $KEYS (use --init na primeira vez)." >&2; exit 1; }
./build.sh
OUT=build/repo
git fetch -q origin repo 2>/dev/null || true
git worktree remove --force "$OUT" 2>/dev/null || true
rm -rf "$OUT"; git worktree prune
if git rev-parse -q --verify origin/repo >/dev/null; then
    git worktree add -q -B repo "$OUT" origin/repo
else
    git worktree add -q --orphan -b repo "$OUT"
fi
docker run --rm -e BASE_URL="$BASE_URL" -v "$PWD/dist":/dist:ro -v "$PWD/$OUT":/repo -v "$KEYS":/keys \
    -v "$PWD/tools/repo-build.sh":/repo-build.sh:ro zelapac-tools bash /repo-build.sh
printf '# Repositório de pacotes do Zelapac\n\nGerado por `tools/publish.sh`. Não edite à mão. Como usar: https://zelapac.henrique.tec.br\n' > "$OUT/README.md"
git -C "$OUT" add -A
git -C "$OUT" commit -q -m "Publica $(sed -n 's/^__version__ = "\(.*\)"/\1/p' src/zelapac.py)" || echo "nada mudou"
[ "${1:-}" = --no-push ] || git -C "$OUT" push -q origin repo
echo "Pronto: $OUT"
