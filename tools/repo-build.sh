#!/bin/bash
# Roda dentro do contêiner de ferramentas. /dist = pacotes novos, /repo = árvore publicada, /keys = GNUPGHOME.
set -euo pipefail
export GNUPGHOME=/keys
KEY=$(gpg --list-secret-keys --with-colons | awk -F: '/^fpr/{print $10; exit}')
[ -n "$KEY" ] || { echo "sem chave de assinatura" >&2; exit 1; }
BASE=${BASE_URL:?}
mkdir -p /repo/apt /repo/rpm /repo/el7
gpg --export "$KEY" > /repo/zelapac.gpg
gpg --armor --export "$KEY" > /repo/zelapac.asc

# Versão publicada é imutável: pacote que já existe não é substituído.
for f in /dist/*.deb; do [ -e "/repo/apt/${f##*/}" ] || cp "$f" /repo/apt/; done
# O pacote legacy (.el7) fica num repositório só dele: "1.el7" > "1" e o EL8+ o pegaria por engano.
for f in /dist/*.rpm; do
    case "$f" in *.el7.noarch.rpm) dir=/repo/el7 ;; *) dir=/repo/rpm ;; esac
    if [ ! -e "$dir/${f##*/}" ]; then
        cp "$f" "$dir/"
        rpmsign --define "_gpg_name $KEY" --addsign "$dir/${f##*/}" >/dev/null
    fi
done

# ---- APT (repositório plano, com by-hash para atravessar o cache do GitHub)
cd /repo/apt
apt-ftparchive packages . > Packages
gzip -9nk -f Packages
mkdir -p by-hash/SHA256
for f in Packages Packages.gz; do cp "$f" "by-hash/SHA256/$(sha256sum "$f" | cut -d' ' -f1)"; done
# mantém os índices das últimas publicações (clientes com Release antigo em cache)
ls -t by-hash/SHA256/* | tail -n +11 | xargs -r rm -f
rm -f Release InRelease Release.gpg
apt-ftparchive -o APT::FTPArchive::Release::Origin=Zelapac -o APT::FTPArchive::Release::Label=Zelapac \
    -o APT::FTPArchive::Release::Acquire-By-Hash=yes release . > /tmp/Release
grep -v ' by-hash/' /tmp/Release > Release
gpg --batch --yes --local-user "$KEY" --digest-algo SHA256 --clearsign -o InRelease Release
gpg --batch --yes --local-user "$KEY" --digest-algo SHA256 -abs -o Release.gpg Release

# ---- DNF e YUM (compressão gz: lida pelo yum do EL7 e por todo dnf do EL8 em diante)
repo() { # repo <pasta> <id> <nome>
    cd "/repo/$1"
    createrepo_c -q --general-compress-type=gz .
    rm -f repodata/repomd.xml.asc
    gpg --batch --yes --local-user "$KEY" --digest-algo SHA256 --detach-sign --armor repodata/repomd.xml
    cat > zelapac.repo <<REPO
[$2]
name=$3
baseurl=$BASE/$1
enabled=1
gpgcheck=1
repo_gpgcheck=1
gpgkey=$BASE/zelapac.asc
metadata_expire=6h
REPO
}
repo rpm zelapac Zelapac
repo el7 zelapac "Zelapac legacy (EL7)"
