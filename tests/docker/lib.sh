#!/bin/bash
# Funções comuns dos testes de integração; o gerenciador (apt ou dnf) é detectado.
export DEBIAN_FRONTEND=noninteractive
if command -v apt-get >/dev/null; then FAM=apt; else FAM=dnf; fi
step(){ echo; echo "── $*"; }
ok(){ echo "  ✔ $*"; }
die(){ echo "  ✘ $*" >&2; exit 1; }
mock(){ python3 -I -c "import json,sys; d=json.load(open('/tmp/mock.json')); print(bool(eval(sys.argv[1])))" "$1"; }
num(){ python3 -I -c "import json,sys; d=json.load(open('/tmp/mock.json')); print(eval(sys.argv[1]))" "$1"; }
settle(){ sleep 0.8; }
expect(){ if [ "$(mock "$2")" = "True" ]; then ok "$1"; else echo "  mock.json:"; cat /tmp/mock.json; die "$1"; fi; }
wait_for(){ local n=0; until eval "$1"; do sleep 2; n=$((n+2)); [ $n -gt "${2:-60}" ] && return 1; done; return 0; }
mkdeb(){ local d; d=$(mktemp -d); mkdir -p "$d/DEBIAN" "$3"
  printf 'Package: %s\nVersion: %s\nArchitecture: all\nMaintainer: t <t@t>\nDescription: demo %s\n' "$1" "$2" "$1" > "$d/DEBIAN/control"
  dpkg-deb -b "$d" "$3/$1_$2_all.deb" >/dev/null; }
aptrepo(){ (cd "$1" && apt-ftparchive packages . > Packages && apt-ftparchive -o "APT::FTPArchive::Release::Suite=$2" release . > Release)
  echo "deb [trusted=yes] file:$1 ./" > "/etc/apt/sources.list.d/$(basename "$1").list"; }
# mkrpm <nome> <versão> <dir> [provides... | R:requer...]  — gera um RPM noarch mínimo
mkrpm(){
  local name=$1 ver=$2 dir=$3; shift 3
  local top; top=$(mktemp -d); mkdir -p "$dir" "$top"/{SPECS,BUILD,RPMS,SRPMS,SOURCES}
  {
    printf 'Name: %s\nVersion: %s\nRelease: 1\nSummary: demo %s\nLicense: MIT\nBuildArch: noarch\n' "$name" "$ver" "$name"
    for p in "$@"; do case "$p" in R:*) printf 'Requires: %s\n' "${p#R:}";; *) printf 'Provides: %s\n' "$p";; esac; done
    printf '%%description\ndemo\n%%files\n'
  } > "$top/SPECS/p.spec"
  rpmbuild -bb --quiet --define "_topdir $top" "$top/SPECS/p.spec" >/dev/null 2>&1 || die "rpmbuild falhou para $name"
  cp "$top"/RPMS/noarch/*.rpm "$dir/"
}
# mkrepo <dir> <id> [updateinfo.xml]
dnfrepo(){
  createrepo_c -q "$1" >/dev/null
  if [ -n "${3:-}" ]; then cp "$3" "$1/updateinfo.xml"; modifyrepo_c "$1/updateinfo.xml" "$1/repodata" >/dev/null; fi
  printf '[%s]\nname=%s\nbaseurl=file://%s\nenabled=1\ngpgcheck=0\nmetadata_expire=0\n' "$2" "$2" "$1" > "/etc/yum.repos.d/$2.repo"
}
# pacote de demonstração no repositório local <id>: demo <nome> <versão> <id>
demo(){ mkdir -p /srv/$3; if [ $FAM = apt ]; then mkdeb "$1" "$2" /srv/$3; else mkrpm "$1" "$2" /srv/$3; fi; }
refresh_repo(){ if [ $FAM = apt ]; then aptrepo /srv/$1 $1; else dnfrepo /srv/$1 $1; fi; }
update_lists(){ if [ $FAM = apt ]; then apt-get update -qq >/dev/null; else dnf -q makecache --refresh >/dev/null; fi; }
pkg_install(){ if [ $FAM = apt ]; then apt-get install -y -qq "$@"; else dnf -y -q install "$@"; fi; }
pkg_install_log(){ if [ $FAM = apt ]; then apt-get install -y "$@"; else dnf -y install "$@"; fi; }
pkg_upgrade(){ if [ $FAM = apt ]; then apt-get install -y -qq --only-upgrade "$@"; else dnf -y -q upgrade "$@"; fi; }
pkg_remove(){ if [ $FAM = apt ]; then apt-get purge -y -qq "$@"; else dnf -y -q remove "$@"; fi; }
installed(){ if [ $FAM = apt ]; then dpkg -s "$1" 2>/dev/null | grep -q '^Status: install ok installed'; else rpm -q "$1" >/dev/null 2>&1; fi; }
