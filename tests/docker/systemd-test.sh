#!/bin/bash
# Uso: tests/docker/systemd-test.sh [debian|rocky|rocky8 ...]   — precisa de dist/ (roda build.sh se faltar).
set -uo pipefail
cd "$(dirname "$0")/../.." || exit 1
ls dist/*.deb dist/*.rpm >/dev/null 2>&1 || ./build.sh >/dev/null || exit 1
fail=0
for os in "${@:-debian rocky rocky8}"; do for o in $os; do
    case $o in
        debian) printf 'FROM debian:13\nRUN apt-get update -qq && apt-get install -y -qq systemd systemd-sysv >/dev/null\nCMD ["/sbin/init"]\n' ;;
        rocky)  printf 'FROM rockylinux:9\nRUN dnf -y -q install systemd >/dev/null\nCMD ["/sbin/init"]\n' ;;
        rocky8) printf 'FROM rockylinux:8\nRUN dnf -y -q install systemd >/dev/null\nCMD ["/sbin/init"]\n' ;;
    esac | docker build -q -t "zelapac-systemd-$o" - >/dev/null
    c="zelapac-systemd-$o-test"; docker rm -f "$c" >/dev/null 2>&1
    docker run -d --name "$c" --privileged --cgroupns=host -v /sys/fs/cgroup:/sys/fs/cgroup:rw --tmpfs /run -v "$PWD":/work:ro "zelapac-systemd-$o" >/dev/null
    sleep 4
    echo "################ $o"
    docker exec "$c" bash /work/tests/docker/inside-systemd.sh || fail=1
    docker rm -f "$c" >/dev/null
done; done
exit $fail
