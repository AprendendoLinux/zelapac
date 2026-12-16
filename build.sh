#!/bin/bash
# Gera dist/zelapac_<versão>-1_all.deb, dist/zelapac-<versão>-1.noarch.rpm e dist/zelapac-<versão>-1.el7.noarch.rpm (legacy).
# Sem dpkg-deb/rpmbuild no sistema, usa contêineres Docker.
set -euo pipefail
cd "$(dirname "$0")" || exit 1
VERSION=$(sed -n 's/^__version__ = "\(.*\)"/\1/p' src/zelapac.py)
[ -n "$VERSION" ] || { echo "não achei __version__" >&2; exit 1; }

if [ "${1:-}" != "--native" ] && { ! command -v rpmbuild >/dev/null || ! command -v dpkg-deb >/dev/null; }; then
    # cria a imagem de compilação (uma vez) e roda este script dentro dela
    printf 'FROM debian:stable-slim\nRUN apt-get update -qq && apt-get install -y -qq rpm >/dev/null\n' \
        | docker build -q -t zelapac-build - >/dev/null
    rm -rf dist          # sem pacotes de versões anteriores misturados
    tar -C . --exclude=.git --exclude=dist --exclude=build -c . \
        | docker run -i --rm zelapac-build bash -c 'mkdir /s && tar -C /s -x && /s/build.sh --native >&2 && tar -C /s -c dist' \
        | tar -x
    ls dist
    exit 0
fi

rm -rf build dist
mkdir -p dist

# conteúdo comum: $1=raiz $2=diretório do programa $3=módulo(s) do gerenciador $4=pasta do empacotamento
stage() {
    local root=$1 lib=$2 backend=$3 pack=$4
    install -d -m 0755 "$root$lib" "$root/usr/sbin" "$root/usr/share/doc/zelapac" "$root/usr/share/man/man8"
    install -m 0755 src/main.py "$root$lib/main.py"
    install -m 0644 src/zelapac.py "$root$lib/zelapac.py"
    for b in $backend; do install -m 0755 "src/$b" "$root$lib/$b"; done
    install -m 0755 packaging/common/migrate.sh "$root$lib/migrate.sh"
    ln -s "$(realpath -m --relative-to=/usr/sbin "$lib/main.py")" "$root/usr/sbin/zelapac"
    install -D -m 0600 "packaging/$pack/zelapac.conf" "$root/etc/zelapac/zelapac.conf"
    install -D -m 0644 "packaging/$pack/zelapac.service" "$root/usr/lib/systemd/system/zelapac.service"
    install -D -m 0644 packaging/common/zelapac.logrotate "$root/etc/logrotate.d/zelapac"
    gzip -9nc packaging/common/zelapac.8 > "$root/usr/share/man/man8/zelapac.8.gz"
    install -m 0644 docs/*.md CHANGELOG.md LICENSE "$root/usr/share/doc/zelapac/"
    install -m 0644 "packaging/$pack/zelapac.conf" "$root/usr/share/doc/zelapac/zelapac.conf.exemplo"
    install -d -m 0750 "$root/var/lib/zelapac"
}

# ---- .deb
DEB=build/deb
stage "$DEB" /usr/lib/zelapac zelapac_apt.py deb
install -d -m 0755 "$DEB/DEBIAN"
SIZE=$(du -sk --exclude=DEBIAN "$DEB" | cut -f1)
sed -e "s/@VERSION@/$VERSION-1/" -e "s/@SIZE@/$SIZE/" packaging/deb/control.in > "$DEB/DEBIAN/control"
install -m 0755 packaging/deb/postinst packaging/deb/prerm packaging/deb/postrm "$DEB/DEBIAN/"
install -m 0644 packaging/deb/conffiles "$DEB/DEBIAN/conffiles"
(cd "$DEB" && find . -type f ! -path './DEBIAN/*' -printf '%P\0' | sort -z | xargs -0 md5sum > DEBIAN/md5sums)
find "$DEB" -type d -exec chmod 0755 {} +
chmod 0750 "$DEB/var/lib/zelapac"
dpkg-deb --root-owner-group -Zxz --build "$DEB" "dist/zelapac_$VERSION-1_all.deb" >/dev/null

# ---- .rpm: $1=pasta de trabalho $2=módulo(s) $3=pasta do empacotamento [defines extras do rpmbuild]
build_rpm() {
    local RPM=$PWD/$1 backend=$2 pack=$3; shift 3
    mkdir -p "$RPM"/{SOURCES,SPECS,BUILD,RPMS,SRPMS}
    stage "$RPM/SOURCES/root" /usr/libexec/zelapac "$backend" "$pack"
    sed "s/@VERSION@/$VERSION/g" packaging/rpm/zelapac.spec > "$RPM/SPECS/zelapac.spec"
    rpmbuild -bb --quiet --nodeps --define "_topdir $RPM" --define "_libexecdir /usr/libexec" --define "_sbindir /usr/sbin" \
        --define "_sysconfdir /etc" --define "_localstatedir /var" --define "_mandir /usr/share/man" \
        --define "_docdir /usr/share/doc" "$@" "$RPM/SPECS/zelapac.spec" >/dev/null
    cp "$RPM"/RPMS/noarch/*.rpm dist/
}
build_rpm build/rpm zelapac_dnf.py rpm
# EL7 (legacy): YUM + Python 2 na coleta; digest SHA-256 e payload xz, legíveis pelo rpm 4.11
build_rpm build/rpm-el7 "zelapac_yum.py zelapac_yum_collect.py" el7 --define "zelapac_el7 1" \
    --define "_source_filedigest_algorithm 8" --define "_binary_filedigest_algorithm 8"
echo "Gerado em dist/:"; ls dist
